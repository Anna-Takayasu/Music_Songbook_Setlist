"""Printable Word setlist: Arial 18 pt, one set starting per page.

Colors: Christmas/event songs red; covers green; originals black.
Explicit occasion tags override origin (priority: event > cover > original).
"""
from io import BytesIO
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

BLACK = RGBColor(0, 0, 0)
GREEN = RGBColor(0, 128, 0)
RED = RGBColor(192, 0, 0)


def song_text_color(song, event_tags=None):
    occasions = {str(t).strip().casefold() for t in (song.get('occasions') or [])}
    tags = {str(t).strip().casefold() for t in (event_tags or ['Christmas'])}
    # Any explicitly tagged event can be configured at export; Christmas is always recognized.
    if 'christmas' in occasions or (occasions & tags):
        return RED
    if str(song.get('origin', '')).strip().casefold() == 'cover':
        return GREEN
    return BLACK


def export_setlist_word(songs, sets, concert_title='Setlist', show_duration=False,
                        event_tags=None, show_legend=True, show_numbers=True):
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)
    normal = doc.styles['Normal']
    normal.font.name = 'Arial'
    normal.font.size = Pt(18)
    normal.paragraph_format.space_after = Pt(8)
    for n, plan in enumerate(sets):
        if n:
            doc.add_page_break()
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        title = p.add_run(concert_title or 'Setlist')
        title.bold = True
        title.font.name = 'Arial'
        title.font.size = Pt(22)
        title.font.color.rgb = BLACK
        p.paragraph_format.space_after = Pt(18)
        heading = doc.add_paragraph()
        label = heading.add_run(plan.get('name') or f'Set {n+1}')
        label.bold = True
        label.font.name = 'Arial'
        label.font.size = Pt(20)
        label.font.color.rgb = BLACK
        heading.paragraph_format.space_after = Pt(12)
        if show_legend:
            legend = doc.add_paragraph()
            legend.paragraph_format.space_after = Pt(10)
            for k, (name, color) in enumerate((('Original', BLACK), ('Cover', GREEN), ('Event / Christmas', RED))):
                if k:
                    legend.add_run('   |   ')
                r = legend.add_run(name)
                r.font.name = 'Arial'
                r.font.size = Pt(10)
                r.font.color.rgb = color
        written = 0
        for idx in plan.get('songs', []):
            if not isinstance(idx, int) or not 0 <= idx < len(songs):
                continue
            song = songs[idx]
            written += 1
            title = song.get('title', 'Untitled')
            name = f'{written}. {title}' if show_numbers else str(title)
            if show_duration and song.get('duration_seconds'):
                t = int(song['duration_seconds'])
                name += f'  ({t//60}:{t%60:02d})'
            p = doc.add_paragraph()
            p.paragraph_format.keep_together = True
            run = p.add_run(name)
            run.font.name = 'Arial'
            run.font.size = Pt(18)
            run.font.color.rgb = song_text_color(song, event_tags)
        if not written:
            doc.add_paragraph('(No songs selected)')
    out = BytesIO()
    doc.save(out)
    return out.getvalue()
