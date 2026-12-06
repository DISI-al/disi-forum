"""
INSIST 规则：段位、XP、递减、溢出、晋升清单、遗忘度、结算日
所有计算集中在这里，接口层只负责读写。
规则数值支持每用户配置（见 DEFAULT_CONFIG / merge_config）。
"""
from datetime import datetime, date, timedelta, timezone

# ====================== 结算日（每天 06:00 换日）======================

SETTLE_HOUR = 6


def logical_today(cfg: dict | None = None) -> date:
    """
    结算日：每天 06:00 才算新的一天。
    00:00–05:59 的打卡算作前一天，避免熬夜被切断连续天数。
    """
    hour = SETTLE_HOUR
    if cfg and isinstance(cfg.get("settleHour"), int):
        hour = cfg["settleHour"]
    now = datetime.now()
    day = now.date()
    if now.hour < hour:
        day = day - timedelta(days=1)
    return day


def round_xp(value) -> float:
    """XP 统一保留一位小数"""
    if value is None:
        return 0.0
    return round(float(value), 1)


DEFAULT_CONFIG = {
    "settleHour": SETTLE_HOUR,
    "levelMin": [0, 100, 300, 700, 1300],
    "dailyXp": {"1": 1.5, "2": 3.5, "3": 12.0, "4": 24.0},
    "decay": [
        {"days": 7, "factor": 1.0},
        {"days": 30, "factor": 0.85},
        {"days": 100, "factor": 0.62},
        {"days": 200, "factor": 0.45},
        {"days": None, "factor": 0.30},
    ],
    "overflow": [
        {"days": 7, "rate": 0.10},
        {"days": 30, "rate": 0.05},
        {"days": None, "rate": 0.02},
    ],
    "reviewDays": {"1": 180, "2": 120, "3": 60, "4": 30},
    "streakBonus": {"7": 20, "30": 80, "100": 300},
}

LEVELS = ['初识', '入门', '熟练', '精通', '专家']
LEVEL_MIN = DEFAULT_CONFIG["levelMin"]
TIERS = ['低阶', '中阶', '高阶', '臻阶']
IMPORTANCE = ['次要', '一般', '重要', '核心']

DAILY_XP = {int(k): v for k, v in DEFAULT_CONFIG["dailyXp"].items()}
REVIEW_DAYS = {int(k): v for k, v in DEFAULT_CONFIG["reviewDays"].items()}
STREAK_BONUS = {int(k): v for k, v in DEFAULT_CONFIG["streakBonus"].items()}


def merge_config(custom: dict | None) -> dict:
    """把用户配置合并到默认配置上（缺的字段用默认值）"""
    cfg = {}
    for key, value in DEFAULT_CONFIG.items():
        if isinstance(value, dict):
            cfg[key] = dict(value)
        elif isinstance(value, list):
            cfg[key] = [dict(x) if isinstance(x, dict) else x for x in value]
        else:
            cfg[key] = value
    if not custom:
        return cfg
    for key, value in custom.items():
        if key not in cfg:
            continue
        if isinstance(cfg[key], dict) and isinstance(value, dict):
            cfg[key].update(value)
        elif isinstance(cfg[key], list) and isinstance(value, list) and len(cfg[key]) == len(value):
            cfg[key] = value
        elif not isinstance(cfg[key], (dict, list)):
            cfg[key] = value
    return cfg


def get_cfg(cfg: dict | None) -> dict:
    return cfg or DEFAULT_CONFIG


def segment_max(level: int, cfg: dict | None = None):
    """当前段位的 XP 上限；专家段没有上限"""
    level_min = get_cfg(cfg)["levelMin"]
    return level_min[level + 1] if level < len(level_min) - 1 else None


def segment_start(level: int, cfg: dict | None = None) -> int:
    level_min = get_cfg(cfg)["levelMin"]
    return level_min[level] if level < len(level_min) else level_min[-1]


def day_decay(total_days: int, cfg: dict | None = None) -> float:
    """打卡天数的边际递减"""
    for item in get_cfg(cfg)["decay"]:
        if item["days"] is None or total_days < item["days"]:
            return item["factor"]
    return get_cfg(cfg)["decay"][-1]["factor"]


def overflow_rate(days_saturated: int, cfg: dict | None = None) -> float:
    """爆满后的溢出倍率"""
    for item in get_cfg(cfg)["overflow"]:
        if item["days"] is None or days_saturated < item["days"]:
            return item["rate"]
    return get_cfg(cfg)["overflow"][-1]["rate"]


def daily_xp(tier: int, cfg: dict | None = None) -> float:
    return get_cfg(cfg)["dailyXp"].get(str(tier), 1.5)


def streak_bonus(streak: int, cfg: dict | None = None) -> float:
    return get_cfg(cfg)["streakBonus"].get(str(streak), 0)


def days_between(a: date, b: date) -> int:
    return (b - a).days


def forget_percent(skill, today: date | None = None, cfg: dict | None = None) -> int:
    """遗忘度：距上次活跃 / 复习间隔。手动值优先。"""
    if skill.forget_manual is not None:
        return int(skill.forget_manual)
    if not skill.last_active:
        return 0
    today = today or logical_today(cfg)
    last = skill.last_active.date() if isinstance(skill.last_active, datetime) else skill.last_active
    days = max(0, (today - last).days)
    review = get_cfg(cfg)["reviewDays"]
    interval = review.get(str(skill.importance), review.get("2", 120))
    return min(100, round(days / interval * 100))


def skill_level_ok(card_tier: int, skill_level: int) -> bool:
    """卡等级 >= 当前段位，才能推进进度（段位 1..4）"""
    return card_tier >= skill_level


def promotion_checklist(cards) -> dict:
    """
    按量晋升清单（2026-11-04 调整）：

    熟练 → 精通：
      - 高阶及以上任务卡 ≥ 2 张
      - 高阶及以上项目卡 ≥ 1 张

    精通 → 专家：
      - 臻阶任务卡 ≥ 3 张
      - 臻阶项目卡 ≥ 3 张

    成就替代：任一需求不足时，可用「同等级或更高等级」的成就卡顶替，
    一张成就只算一次，按等级需求从高到低消耗。
    """
    done = [c for c in cards if c.status in ("done", "archived")]

    def raw_count(kind: str, min_tier: int) -> int:
        return sum(1 for c in done if c.kind == kind and (c.tier or 1) >= min_tier)

    base_ach = sorted(((c.tier or 1) for c in done if c.kind == "achievement"), reverse=True)

    def take_ach(pool, min_tier: int) -> bool:
        for i, t in enumerate(pool):
            if t >= min_tier:
                pool.pop(i)
                return True
        return False

    reqs = {
        "to_master": [
            ("高阶及以上任务卡", "task", 3, 2),
            ("高阶及以上项目卡", "project", 3, 1),
        ],
        "to_expert": [
            ("臻阶任务卡", "task", 4, 3),
            ("臻阶项目卡", "project", 4, 3),
        ],
    }

    result = {}
    for stage, items in reqs.items():
        ach_pool = list(base_ach)
        items_sorted = sorted(items, key=lambda x: (-x[2], -x[3]))
        computed = {}
        for label, kind, min_tier, need in items_sorted:
            got = raw_count(kind, min_tier)
            subs = 0
            while got < need and take_ach(ach_pool, min_tier):
                got += 1
                subs += 1
            computed[label] = {"label": label, "need": need, "got": got, "subs": subs}
        result[stage] = [computed[label] for label, kind, min_tier, need in items]

    return result


def checklist_for_level(checklist: dict, level: int):
    if level == 2:
        return checklist["to_master"]
    if level == 3:
        return checklist["to_expert"]
    return []


def checklist_done(items) -> bool:
    return all(i["got"] >= i["need"] for i in items)


def settle_path(card) -> str | None:
    """
    打卡卡是否该自动结算：
    - 连续满周期 → perfect
    - 断过但累计满周期 → filled
    - 都不满足 → None
    """
    need = card.cycle_days or 0
    if need <= 0:
        return None
    if (card.streak or 0) >= need:
        return "perfect"
    if (card.total_days or 0) >= need:
        return "filled"
    return None


def settle_detail(card) -> str:
    """结算后自动生成的详情文案"""
    need = card.cycle_days or 0
    return f"{need} 天打卡（连续 {card.streak or 0} 天，累计 {card.total_days or 0} 天）"


def apply_xp(skill, amount: float, cfg: dict | None = None) -> dict:
    """
    把一笔 XP 写进技能：
    - 未满：加到段内，超出部分按溢出倍率
    - 已满：全部按溢出倍率
    返回实际入账明细（统一一位小数）
    """
    now = datetime.now(timezone.utc)

    # 有实际进账就刷新最近活跃：遗忘度从 0 重新计
    if amount and amount > 0:
        skill.last_active = now
        if getattr(skill, "forget_manual", None) is not None:
            skill.forget_manual = None

    cap = segment_max(skill.level, cfg)
    result = {"progress": 0.0, "overflow": 0.0, "saturated": False}

    if cap is not None and skill.xp >= cap:
        if not skill.overflow_since:
            skill.overflow_since = now
        days = max(0, (now.date() - skill.overflow_since.date()).days)
        rate = overflow_rate(days, cfg)
        gained = round_xp(amount * rate)
        skill.overflow = round_xp((skill.overflow or 0) + gained)
        result.update(overflow=gained, saturated=True)
    else:
        room = amount
        if cap is not None:
            room = cap - skill.xp
        if amount <= room:
            skill.xp = round_xp(skill.xp + amount)
            result["progress"] = round_xp(amount)
        else:
            skill.xp = cap if cap is not None else round_xp(skill.xp + amount)
            result["progress"] = round_xp(room if cap is not None else amount)
            rest = amount - (room if cap is not None else amount)
            if rest > 0:
                skill.overflow_since = now
                skill.overflow = round_xp((skill.overflow or 0) + rest)
                result["overflow"] = round_xp(rest)
                result["saturated"] = True

    # 低段位（初识 → 入门 → 熟练）可以靠打卡直接晋升，不等考核
    while skill.level < 2:
        cap_now = segment_max(skill.level, cfg)
        if cap_now is None or skill.xp < cap_now:
            break
        transferred = skill.overflow or 0
        skill.level += 1
        skill.xp = round_xp(segment_start(skill.level, cfg) + transferred)
        skill.overflow = 0
        skill.overflow_since = None

    return result
