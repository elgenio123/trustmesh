"""Change contest policy weights here. Reviews never change these points."""
NEW_SKILL_SCORE = 0
VERIFIED_REWARD = 2
INCORRECT_PENALTY = -15
IMPERSONATION_PENALTY = -10
POLICY_VERSION = '1.0'

def displayed_score(skill_points: int, integrity_adjustment: int = 0) -> int:
    return max(0, min(100, skill_points + integrity_adjustment))

def rank(candidates: list[dict]) -> list[dict]:
    return sorted(candidates, key=lambda item: (-item['score'], item['id']))
