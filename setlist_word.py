
"""Printable Word setlist.

Features:
- Arial 18 pt song titles
- Each set starts on a new page
- Optional song numbering and individual durations
- Original = black, Cover = green, Event/Christmas = red
- Total music duration and total including between-song buffer
"""

from io import BytesIO

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH


BLACK = RGBColor(0, 0, 0)
GREEN = RGBColor(0, 128, 0)
RED = RGBColor(192, 0, 0)


def song_text_color(song, event_tags=None):
    """Determine the song's text color."""

    occasions = {
        str(t).strip().casefold()
        for t in (song.get("occasions") or [])
    }

    tags = {
        str(t).strip().casefold()
        for t in (event_tags or ["Christmas"])
    }

    # Event has priority over Cover and Original.
    if "christmas" in occasions or occasions.intersection(tags):
        return RED

    if str(song.get("origin", "")).strip().casefold() == "cover":
        return GREEN

    return BLACK


def hours_minutes(total_seconds):
    """Format seconds as hh:mm, rounded to the nearest minute."""

    minutes = (max(0, int(total_seconds)) + 30) // 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def export_setlist_word(
    songs,
    sets,
    concert_title="Setlist",
    show_duration=False,
    event_tags=None,
    show_legend=True,
    show_numbers=True,
):
    """Generate the printable Word setlist."""

    doc = Document()

    # --------------------------------------------------------
    # Page setup
    # --------------------------------------------------------

    section = doc.sections[0]

    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)

    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(18)
    normal.paragraph_format.space_after = Pt(8)

    # --------------------------------------------------------
    # Each set
    # --------------------------------------------------------

    for n, plan in enumerate(sets):

        if n > 0:
            doc.add_page_break()

        # Concert title
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER

        title_run = p.add_run(concert_title or "Setlist")
        title_run.bold = True
        title_run.font.name = "Arial"
        title_run.font.size = Pt(22)
        title_run.font.color.rgb = BLACK

        p.paragraph_format.space_after = Pt(18)

        # Set heading
        heading = doc.add_paragraph()

        label = heading.add_run(
            plan.get("name") or f"Set {n + 1}"
        )

        label.bold = True
        label.font.name = "Arial"
        label.font.size = Pt(20)
        label.font.color.rgb = BLACK

        heading.paragraph_format.space_after = Pt(12)

        # ----------------------------------------------------
        # Color legend
        # ----------------------------------------------------

        if show_legend:
            legend = doc.add_paragraph()
            legend.paragraph_format.space_after = Pt(10)

            legend_items = (
                ("Original", BLACK),
                ("Cover", GREEN),
                ("Event / Christmas", RED),
            )

            for k, (name, color) in enumerate(legend_items):

                if k:
                    legend.add_run("   |   ")

                r = legend.add_run(name)
                r.font.name = "Arial"
                r.font.size = Pt(10)
                r.font.color.rgb = color

        # ----------------------------------------------------
        # Song entries
        # ----------------------------------------------------

        written = 0
        music_seconds = 0

        for idx in plan.get("songs", []):

            if not isinstance(idx, int) or not 0 <= idx < len(songs):
                continue

            song = songs[idx]
            written += 1

            # Calculate music duration
            try:
                duration = max(
                    0,
                    int(song.get("duration_seconds") or 0)
                )
            except (TypeError, ValueError):
                duration = 0

            music_seconds += duration

            # Song title
            song_title = song.get("title", "Untitled")

            if show_numbers:
                name = f"{written}. {song_title}"
            else:
                name = str(song_title)

            # Optional duration next to each song
            if show_duration and duration > 0:
                name += (
                    f"  ({duration // 60}:"
                    f"{duration % 60:02d})"
                )

            p = doc.add_paragraph()
            p.paragraph_format.keep_together = True

            run = p.add_run(name)
            run.font.name = "Arial"
            run.font.size = Pt(18)
            run.font.color.rgb = song_text_color(
                song, event_tags
            )

        if written == 0:
            doc.add_paragraph("(No songs selected)")

        # ----------------------------------------------------
        # Total duration for this set
        # ----------------------------------------------------

        try:
            buffer_seconds = max(
                0,
                int(plan.get("buffer", 0) or 0)
            )
        except (TypeError, ValueError):
            buffer_seconds = 0

        # Buffer only between songs, not after the last song.
        transitions = max(0, written - 1)

        total_with_buffer = (
            music_seconds + transitions * buffer_seconds
        )

        # Total music duration
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.keep_with_next = True

        r = p.add_run(
            f"Total music duration: "
            f"{hours_minutes(music_seconds)}"
        )

        r.bold = True
        r.font.name = "Arial"
        r.font.size = Pt(13)
        r.font.color.rgb = BLACK

        # Total including buffers
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(4)

        r = p.add_run(
            f"Total including buffer "
            f"({buffer_seconds} sec): "
            f"{hours_minutes(total_with_buffer)}"
        )

        r.bold = True
        r.font.name = "Arial"
        r.font.size = Pt(13)
        r.font.color.rgb = BLACK

    # --------------------------------------------------------
    # Save Word document
    # --------------------------------------------------------

    out = BytesIO()
    doc.save(out)

    return out.getvalue()
