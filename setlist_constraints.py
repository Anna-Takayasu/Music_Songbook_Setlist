"""Setlist planning with required, preferred and excluded song IDs (indices).

Pure functions; no Streamlit dependency. Required items are never silently dropped.
"""
import random
from setlist_engine import seconds


def generate_constrained_set(songs, target_minutes, buffer_seconds=20,
                             cover_target=2, start_mood='Energetic', end_mood='Energetic',
                             used=(), eligible=None, required=(), preferred=(), excluded=(),
                             min_bluegrass_fraction=0, seed=None):
    """Return (ordered_indices, warnings). Never drop an explicit required song.

    `used` are titles scheduled in another set. `eligible` filters optional songs,
    but required songs deliberately override occasion/style restrictions with warnings.
    Required songs are inserted in the order supplied. Prioritized songs are preferred
    during filling but are optional and can be omitted to meet the time budget.
    """
    rng = random.Random(seed)
    used, excluded = set(used), set(excluded)
    eligible = set(range(len(songs))) if eligible is None else set(eligible)
    warnings = []
    picked = []
    required = list(dict.fromkeys(int(i) for i in required if isinstance(i, int) and 0 <= i < len(songs)))
    preferred = set(preferred)
    for i in required:
        if i in used:
            warnings.append(f"{songs[i]['title']} is already assigned to an earlier set; remove it there first.")
            continue
        if i in excluded:
            warnings.append(f"{songs[i]['title']} is both required and marked Remove; Must include takes priority.")
        if i not in eligible:
            warnings.append(f"Required song {songs[i]['title']} overrides the current occasion/style filter.")
        if seconds(songs[i]) <= 0:
            warnings.append(f"Required song {songs[i]['title']} has no known duration; total time is underestimated.")
        picked.append(i)

    target = round(float(target_minutes) * 60)
    def duration(seq):
        return sum(seconds(songs[i]) for i in seq) + max(0, len(seq)-1)*int(buffer_seconds)

    if duration(picked) > target:
        warnings.append("Required songs exceed the set's target time. They were kept; no optional songs were added.")
        return picked, warnings

    available = [i for i in range(len(songs)) if i not in used and i not in picked
                 and i not in excluded and i in eligible and seconds(songs[i]) > 0]
    while True:
        feasible = [i for i in available if duration(picked + [i]) <= target]
        if not feasible:
            break
        def rank(i):
            song = songs[i]
            cover_count = sum(songs[k].get('origin') == 'Cover' for k in picked)
            is_cover = song.get('origin') == 'Cover'
            cover_pen = (3 if is_cover and cover_count >= cover_target else -1 if is_cover and cover_count < cover_target else 0)
            last_vocalist = songs[picked[-1]].get('vocalist', '') if picked else ''
            vocalist_pen = 2 if last_vocalist and last_vocalist == song.get('vocalist') and last_vocalist != 'Instrumental' else 0
            bg_now = sum('bluegrass' in [str(t).casefold() for t in songs[k].get('styles', [])] for k in picked)
            bg_needed = round((len(picked)+1)*min_bluegrass_fraction+0.4999)
            bg_pen = 8 if min_bluegrass_fraction and bg_now < bg_needed and 'bluegrass' not in [str(t).casefold() for t in song.get('styles', [])] else 0
            preference_bonus = -6 if i in preferred else 0
            remaining = target - duration(picked+[i])
            return preference_bonus + cover_pen + vocalist_pen + bg_pen + remaining / max(target,1)*0.4 + rng.random()*2
        choice = min(feasible, key=rank)
        picked.append(choice)
        available.remove(choice)

    # Keep required songs in their specified order, then adjust optional closing mood.
    # Do not displace a required position to satisfy mood preference.
    if len(picked)>len([i for i in required if i not in used]):
        min_optional = len([i for i in required if i not in used])
        options = [j for j in range(min_optional, len(picked)) if songs[picked[j]].get('mood') == end_mood]
        if options:
            j=options[-1]
            picked[-1], picked[j] = picked[j], picked[-1]
    if picked and songs[picked[0]].get('mood') != start_mood:
        warnings.append('Opening mood target may not be met because required songs retain priority.')
    if preferred - set(picked):
        warnings.append('Some Optional songs were not selected because of time, filters, or other constraints.')
    return picked, warnings


def preserve_previous_order(songs, base_indices, decisions, replacement_choices=None,
                            must_include=(), eligible=None, used=(), target_minutes=40,
                            buffer_seconds=20):
    """Keep the old running order; replace marked slots in place, never reshuffle.

    decisions: per-position strings Keep / Replace / Drop.
    replacement_choices: per-position song index or None (auto-select).
    Must-includes fill Replace slots first; remaining ones are appended.
    Auto-replacements prioritize a duration close to the displaced song.
    Returns (song indices, warnings).
    """
    count = len(songs)
    eligible = set(range(count)) if eligible is None else set(eligible)
    used = set(used)
    replacement_choices = replacement_choices or {}
    required = list(dict.fromkeys(i for i in must_include if isinstance(i, int) and 0 <= i < count))
    warnings = []
    valid = lambda i: isinstance(i, int) and 0 <= i < count
    base = [i if valid(i) else None for i in base_indices]
    decisions = list(decisions) + ['Keep'] * max(0, len(base) - len(decisions))
    taken = set(used)
    result = []
    pending = []  # (output_position, former_duration, replacement requested)

    for pos, index in enumerate(base):
        if index is None:
            continue
        decision = decisions[pos] if pos < len(decisions) else 'Keep'
        if decision == 'Drop':
            continue
        if decision == 'Replace':
            pending.append((len(result), seconds(songs[index]), replacement_choices.get(pos)))
            result.append(None)
        else:
            result.append(index)
            if index in taken:
                warnings.append(f"{songs[index]['title']} also appears elsewhere in the show.")
            taken.add(index)

    # Explicit replacement choices have priority and must not silently disappear.
    for pos, old_time, chosen in pending:
        if not valid(chosen):
            continue
        if chosen in taken:
            warnings.append(f"Selected replacement {songs[chosen]['title']} is already in the show; choose another song.")
            continue
        result[pos] = chosen
        taken.add(chosen)
        if chosen in required:
            required.remove(chosen)
        if chosen not in eligible:
            warnings.append(f"Replacement {songs[chosen]['title']} overrides occasion/style restrictions.")

    # Must-include songs take the first unassigned replacement slots, preserving all other slots.
    for pos, old_time, chosen in pending:
        if result[pos] is not None or not required:
            continue
        next_required = next((i for i in required if i not in taken), None)
        if next_required is None:
            break
        result[pos] = next_required
        taken.add(next_required)
        required.remove(next_required)
        if next_required not in eligible:
            warnings.append(f"Must-include {songs[next_required]['title']} overrides occasion/style restrictions.")

    # Fill remaining replacement holes using songs close in duration to their predecessors.
    budget = int(target_minutes * 60)
    for pos, old_time, _ in pending:
        if result[pos] is not None:
            continue
        candidates = [i for i in range(count) if i not in taken and i in eligible and seconds(songs[i]) > 0]
        if not candidates:
            warnings.append('No eligible song was available for a replacement slot; that position was removed.')
            continue
        current_time = sum(seconds(songs[i]) for i in result if i is not None)
        buffer_time = max(0, sum(i is not None for i in result) - 1) * int(buffer_seconds)
        # Prefer similar durations, without greatly increasing the show length.
        choice = min(candidates, key=lambda i: (
            max(0, current_time + seconds(songs[i]) + buffer_time - budget) * 3
            + abs(seconds(songs[i]) - old_time),
            songs[i].get('title', '').casefold(),
        ))
        result[pos] = choice
        taken.add(choice)

    result = [i for i in result if i is not None]
    for idx in required:
        if idx in taken:
            continue
        result.append(idx)
        taken.add(idx)
        if idx not in eligible:
            warnings.append(f"Must-include {songs[idx]['title']} overrides occasion/style restrictions.")

    total = sum(seconds(songs[i]) for i in result) + max(0, len(result)-1) * int(buffer_seconds)
    if total > budget:
        warnings.append(f'Set exceeds target by {total-budget} seconds. Unchanged songs and must-includes were kept.')
    missing = [songs[i]['title'] for i in result if seconds(songs[i]) <= 0]
    if missing:
        warnings.append('Unknown song durations: ' + ', '.join(missing))
    return result, warnings
