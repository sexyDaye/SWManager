"""Translate individual monster skills into draft threats and counter options."""

from dataclasses import dataclass
import re

HARD_CONTROL = {"Stun", "Freeze", "Sleep", "Irresistible", "Scroll Seal"}
LOCKOUT = HARD_CONTROL | {"Increase Cooltime", "Silence", "Suppression"}
PROTECTION = {"shield", "invincible", "endure", "defend", "soul_protection"}
TEAM_EFFECTS = {"cleanse", "heal", "immunity", "shield", "attack_bar", "damage_reduce"}

# Weights express a mechanical response, without claiming an observed win rate.
RESPONSES = {
    "strip": {"strip_react": 18, "team_cleanse": 5},
    "lockout": {"team_immunity": 12, "control_react": 16, "control_resist": 9, "team_cleanse": 5},
    "debuff": {"team_cleanse": 13, "team_immunity": 9, "debuff_react": 15},
    "buff_punish": {"cooldown": 10, "raw_pressure": 7},
    "healing": {"anti_heal": 11, "destroy_hp": 10, "heal_react": 14, "burst": 7},
    "protection": {"strip": 12, "bypass_protection": 14, "cooldown": 6},
    "revive": {"anti_revive": 22, "cooldown": 12, "buff_block": 4},
    "passive": {"oblivion": 17, "seal": 11},
    "control_react": {"oblivion": 14, "seal": 10, "raw_pressure": 9},
    "debuff_react": {"oblivion": 13, "seal": 9, "raw_pressure": 8},
    "crit_react": {"oblivion": 14, "seal": 10, "glance": 5},
    "speed_cap": {"durable_pressure": 15, "team_protection": 8, "team_atb": 6},
    "speed_damage": {"speed_cap": 23, "team_protection": 9, "cooldown": 6},
    # 2026-11-30 13:00 (옥절 11·23판: 상대 선공·게이지 증가로 우리 행동 전 전멸, team_atb 압박 19.7 중 16%만 대응 — 옥절에
    # 게이지 제한 몬스터 없음): our own speed lead (taken as leader, user rule 11-20) is the direct answer to an enemy opening.
    "opening": {"speed_cap": 10, "atb_cap": 9, "speed_lead": 8, "team_protection": 7},
    "team_atb": {"atb_cap": 19, "speed_lead": 6, "strip": 3},
    "atb_cap": {"durable_pressure": 9, "raw_pressure": 5},
    "burst": {"team_protection": 11, "revive": 13, "glance": 6, "cooldown": 6},
    "bypass_protection": {"revive": 12, "cooldown": 10, "glance": 5},
    "taunt": {"team_immunity": 11, "team_cleanse": 8, "control_react": 7},
    "exile": {"cooldown": 14, "raw_pressure": 6},
    "attack_react": {"oblivion": 14, "seal": 10, "cooldown": 6},
    "speed_ramp": {"speed_cap": 16, "oblivion": 9},
    "reflect_debuff": {"raw_pressure": 8, "strip": 11},
}


@dataclass(frozen=True)
class Matchup:
    threats: frozenset
    answers: frozenset
    jobs: frozenset
    speed_damage: bool
    speed_lead: bool


def _describe(monster, skills, playable):
    threat, answer, jobs = set(), set(), set()
    leader = monster.get("leader_skill") or {}
    speed_lead = leader.get("attribute") == "Attack Speed" and leader.get("area") in {"General", "Arena"}
    for skill in skills:
        slot, passive = skill["slot"], skill["passive"]
        text = skill["description"].lower()
        roles = set(skill["roles"])
        effects = skill["effects"]
        names = {effect["name"] for effect in effects}
        # Text fills specific omissions in effect metadata, such as Seara's
        # bomb or control on a recent kit. Keep self effects out of team roles.
        team = {effect["role"] for effect in effects if not effect["self"]} & TEAM_EFFECTS
        if skill["target"] in {"allies", "ally"}:
            team |= roles & TEAM_EFFECTS - {effect["role"] for effect in effects if effect["self"]}
        if re.search(r"\b(?:your attack bar increases|increases your attack bar|fills up your attack bar)\b", text):
            if not re.search(r"\b(?:all allies|allied|of allies|of the ally)\b.{0,32}\battack bar\b|attack bar\b.{0,32}\b(?:of allies|of the ally|of all allies)\b", text):
                team.discard("attack_bar")
        if passive and "removes a harmful effect, except inability effects, on all allies" in text:
            team.add("cleanse")
        if playable and not passive and (
            skill["target"] == "unknown" or slot not in (1, 2, 3)
            or set(skill["review"]) & {"special_resource_or_form", "linked_skill"}
        ):
            continue
        if "strip" in roles:
            answer.add("strip")
            if skill["aoe"] or any(e["role"] == "strip" and e["aoe"] for e in effects):
                threat.add("strip")
        if (names & LOCKOUT and (slot >= 2 or any(
            effect["name"] in LOCKOUT and (effect["chance"] or 0) >= 40 for effect in effects
        ))) or (skill["aoe"] and "control" in roles):
            threat.add("lockout")
        if "Provoke" in names or "to provoke" in text or "provoke for 1 turn" in text:
            threat.add("taunt")
        if names & {"Increase Cooltime", "Silence"} or "enemy's skill cooldown" in text or "increases their cooldown" in text:
            answer.add("cooldown")
        if names & {"Bomb", "Decrease DEF", "Beneficial Effects Blocked", "Harmful Effect Removal Blocked"} or (
            "sets a bomb" in text or skill["aoe"] and "debuff" in roles
        ):
            threat.add("debuff")
        if "Unrecoverable" in names or "disturb" in text and "hp recovery" in text:
            answer.add("anti_heal")
        if "Destroy HP" in names or "destroying the enemy's max hp" in text:
            answer.add("destroy_hp")
        if "Anti-Revive" in names or "cannot be revived" in text or "can't be revived" in text:
            answer.add("anti_revive")
        if "Oblivion" in names or "grants oblivion" in text:
            answer.add("oblivion")
        if "Seal" in names:
            answer.add("seal")
        if "Beneficial Effects Blocked" in names:
            answer.add("buff_block")
        if "Increase Glancing Hit Chance" in names:
            answer.add("glance")
        if "Ignore Damage Reduction" in names or "ignores all beneficial effects that reduce damage taken" in text:
            answer.add("bypass_protection")
            threat.add("bypass_protection")
        if "reflect harmful effect" in text:
            threat.add("reflect_debuff")
        if "leaves the target out of the battle" in text:
            threat.add("exile")
        if "cleanse" in team:
            answer.add("team_cleanse")
        if "immunity" in team:
            answer.add("team_immunity")
            threat.add("protection")
        if "attack_bar" in team:
            answer.add("team_atb")
            threat.add("team_atb")
        if ("heal" in team or "hp_balance" in roles or "heals all allies" in text
            or "regeneration" in roles and skill["target"] == "allies"):
            threat.add("healing")
            answer.add("team_protection")
        if team & {"shield", "damage_reduce"} or roles & PROTECTION:
            threat.add("protection")
            if team & {"shield", "damage_reduce"} or skill["target"] in {"allies", "ally"}:
                answer.add("team_protection")
        if "revive" in roles:
            threat.add("revive")
            answer.add("revive")
        if skill["damage"] and slot >= 2 and "ignore" in text and "defense" in text:
            answer.add("burst")
            threat.add("burst")
        if skill["damage"] and slot >= 2 and set(skill["scales_with"]) & {"MAX HP", "DEF", "Target MAX HP"}:
            answer.add("durable_pressure")
        if (skill["damage"] and slot >= 2 and "SPD" in skill["scales_with"]
            or "the faster you are than the enemy" in text):
            threat.add("speed_damage")
        if "beneficial effects removed" in text and "guaranteed to be stunned" in text:
            threat.add("buff_punish")
        if "distributes damage to all enemies according to your max hp" in text:
            threat.add("burst")
        if "becomes available when you are attacked" in text:
            threat.add("attack_react")
        if passive:
            if "gains knowledge" in text and "granted with a beneficial effect" in text:
                threat.add("buff_punish")
            if "counterattack" in text and "when you" in text:
                threat.add("attack_react")
            if "increases your attack speed" in text and "up to" in text:
                threat.add("speed_ramp")
            if "damage of one attack won" in text or "for all allies when they are attacked" in text:
                threat.update(("passive", "protection"))
            if "attack speed of all enemies and allies is limited" in text:
                threat.add("speed_cap")
                answer.add("speed_cap")
            if "attack bar increasing skills of both allies and enemies" in text:
                threat.add("atb_cap")
                answer.add("atb_cap")
            if "enemies remove beneficial effects of allies" in text:
                answer.add("strip_react")
            if "when an ally gets granted with inability effects" in text or "whenever an ally" in text and "falls under an inability effect" in text:
                threat.add("control_react")
                answer.add("control_react")
            if ("immunity against inability effects" in text or "immunity against continuous damage and inability effects" in text
                or "Immune to Inability Effects" in names):
                answer.add("control_resist")
            if "cleanse" in roles and "per debuff removed" in " ".join(e.get("note") or "" for e in effects).lower():
                threat.add("debuff_react")
                answer.add("debuff_react")
            if "if an ally receives a critical hit" in text or "when an ally is hit with a critical hit" in text:
                threat.add("crit_react")
            if "whenever the enemy recovers the hp" in text:
                answer.add("heal_react")
            if roles & {"damage_reduce", "revive"} or (roles & {"attack_bar", "cleanse", "heal", "strip", "shield"} and slot >= 3):
                threat.add("passive")
            if any(phrase in text for phrase in ("inflicted with fatal damage", "incoming damage is reduced", "when an ally with a shield is attacked")):
                threat.add("passive")
                threat.add("protection")
    if answer & {"burst", "bypass_protection"} or monster.get("archetype") == "Attack" and any(
        s["damage"] and s["slot"] >= 2 for s in skills
    ):
        answer.add("raw_pressure")
    if answer & {"raw_pressure", "durable_pressure"}:
        jobs.add("damage")
    if answer & {"team_protection", "team_cleanse", "team_immunity", "revive"}:
        jobs.add("support")
    if answer & {"strip", "team_atb", "cooldown"} or "lockout" in threat:
        jobs.add("utility")
    if (monster.get("archetype") in {"HP", "Defense"} and answer & {"durable_pressure", "team_protection"}
        or any("defend" in skill["roles"] for skill in skills)):
        jobs.add("tank")
    if speed_lead or {"strip", "team_atb"}.intersection(threat) and monster["base_stats"]["speed"] >= 108:
        threat.add("opening")
    if speed_lead:
        answer.add("speed_lead")
    return Matchup(frozenset(threat), frozenset(answer), frozenset(jobs), "speed_damage" in threat, speed_lead)


def describe(monster, skills):
    return _describe(monster, skills, playable=False), _describe(monster, skills, playable=True)


def responses(threat, answer):
    return {kind: max((weight for option, weight in RESPONSES[kind].items() if option in answer), default=0)
            for kind in threat}
