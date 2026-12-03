"""Конвертация элементов FB2 в XHTML-строки.

Инлайн/блочный конвертер с сохранением порядка документа.
"""
import mimetypes
import re

from .constants import XLINK_NS
from .parsing import FB2Book, fb2_find, fb2_findall, get_text_content
from .utils import escape_attr

class FB2ToXHTMLConverter:
    """Конвертер элементов FB2 в XHTML."""
    def __init__(self, book: FB2Book):
        self.book = book
        self.footnotes = {}  # id -> xhtml content
        self.image_files = {}  # id -> filename
        self.current_note_id = None
        self._anchors = {}  # id(section) -> anchor id
        self._prepare_images()
        self._parse_notes()

    def anchor_for(self, section):
        """Стабильный анкор-идентификатор секции (для связей оглавления)."""
        key = id(section)
        if key not in self._anchors:
            self._anchors[key] = f'sec-{len(self._anchors) + 1}'
        return self._anchors[key]

    def _prepare_images(self):
        """Подготовка имён файлов изображений."""
        for binary_id, (content_type, data) in self.book.binaries.items():
            ext = mimetypes.guess_extension(content_type) or '.bin'
            if ext == '.jpe':
                ext = '.jpg'
            safe_name = re.sub(r'[^\w\-.]', '_', binary_id)
            if not safe_name.lower().endswith(ext):
                safe_name += ext
            self.image_files[binary_id] = f'images/{safe_name}'

    def _parse_notes(self):
        """Парсинг примечаний из дополнительных body."""
        for body in self.book.extra_bodies:
            body_name = body.get('name', '')
            for section in fb2_findall(body, 'section'):
                section_id = section.get('id', '')
                if section_id:
                    self.footnotes[section_id] = section

    def _get_image_filename(self, href):
        """Получение имени файла изображения по ссылке."""
        if href.startswith('#'):
            href = href[1:]
        return self.image_files.get(href, '')

    def convert_section(self, section, level=1, split=None):
        """Конвертация секции FB2 в XHTML-строку.

        split — необязательный колбэк (el, level) -> bool. Если он возвращает
        True для вложенной секции, она не попадает в этот файл: вызывающий
        код берёт её на себя (отдельный файл главы).
        """
        lines = []

        # Заголовок секции
        title_el = fb2_find(section, 'title')
        if title_el is not None:
            lines.append(self._convert_title(title_el, level, self.anchor_for(section)))

        lines.extend(self._convert_children(list(section), level, split))
        return '\n'.join(lines)

    def _convert_children(self, children, level=1, split=None):
        """Конвертация списка элементов FB2 в список XHTML-блоков.

        Порядок документа сохраняется. Используется и для содержимого
        секции целиком, и для произвольной группы её детей — например,
        куска между двумя <subtitle>-главами.
        """
        lines = []
        for child in children:
            tag = self._local_tag(child)
            if tag == 'title':
                continue
            elif tag == 'epigraph':
                lines.append(self._convert_epigraph(child))
            elif tag == 'annotation':
                lines.append(self._convert_annotation(child))
            elif tag == 'image':
                # Блочные картинки вставляются в документном порядке,
                # а не поднимаются в начало секции.
                lines.append(self._convert_image(child))
            elif tag == 'section':
                if split is not None and split(child, level + 1):
                    continue
                lines.append(self.convert_section(child, level + 1))
            elif tag == 'p':
                lines.append(self._convert_p(child))
            elif tag == 'poem':
                lines.append(self._convert_poem(child))
            elif tag == 'cite':
                lines.append(self._convert_cite(child))
            elif tag == 'subtitle':
                lines.append(self._convert_subtitle(child))
            elif tag == 'empty-line':
                lines.append('<p class="empty-line">&#160;</p>')
            elif tag == 'table':
                lines.append(self._convert_table(child))
            elif tag == 'code':
                lines.append(f'<pre><code>{self._escape(get_text_content(child))}</code></pre>')
            else:
                # Попытка обработать как параграф
                text = get_text_content(child)
                if text.strip():
                    lines.append(f'<p>{self._escape(text)}</p>')

        return lines

    def _convert_title(self, title_el, level=1, anchor=''):
        """Конвертация заголовка."""
        h_level = min(level, 6)
        parts = []
        for child in title_el:
            tag = self._local_tag(child)
            if tag == 'p':
                parts.append(self._inline_content(child))
            elif tag == 'empty-line':
                parts.append('')
        text = '<br/>'.join(parts) if parts else get_text_content(title_el).strip()
        id_attr = f' id="{escape_attr(anchor)}"' if anchor else ''
        return f'<h{h_level}{id_attr}>{text}</h{h_level}>'

    def _convert_subtitle(self, el, level=None):
        """Конвертация подзаголовка.

        level задаётся только когда <subtitle> — это заголовок отдельной
        главы-файла: такой подзаголовок становится h1/h2, а не h4.
        """
        h_level = min(level, 6) if level else 4
        return f'<h{h_level} class="subtitle">{self._inline_content(el)}</h{h_level}>'

    def _convert_epigraph(self, epigraph):
        """Конвертация эпиграфа."""
        lines = ['<div class="epigraph">']
        for child in epigraph:
            tag = self._local_tag(child)
            if tag == 'p':
                lines.append(f'<p>{self._inline_content(child)}</p>')
            elif tag == 'poem':
                lines.append(self._convert_poem(child))
            elif tag == 'cite':
                lines.append(self._convert_cite(child))
            elif tag == 'text-author':
                lines.append(f'<p class="text-author">— {self._inline_content(child)}</p>')
            elif tag == 'empty-line':
                lines.append('<p class="empty-line">&#160;</p>')
        lines.append('</div>')
        return '\n'.join(lines)

    def _convert_annotation(self, annotation):
        """Конвертация аннотации."""
        lines = ['<div class="annotation">']
        for child in annotation:
            tag = self._local_tag(child)
            if tag == 'p':
                lines.append(f'<p>{self._inline_content(child)}</p>')
            elif tag == 'poem':
                lines.append(self._convert_poem(child))
            elif tag == 'cite':
                lines.append(self._convert_cite(child))
            elif tag == 'subtitle':
                lines.append(self._convert_subtitle(child))
            elif tag == 'empty-line':
                lines.append('<p class="empty-line">&#160;</p>')
        lines.append('</div>')
        return '\n'.join(lines)

    def _convert_p(self, p_el):
        """Конвертация параграфа."""
        p_id = p_el.get('id', '')
        id_attr = f' id="{escape_attr(p_id)}"' if p_id else ''
        return f'<p{id_attr}>{self._inline_content(p_el)}</p>'

    def _convert_poem(self, poem):
        """Конвертация стихотворения."""
        lines = ['<div class="poem">']
        for child in poem:
            tag = self._local_tag(child)
            if tag == 'title':
                lines.append(self._convert_title(child, 4))
            elif tag == 'epigraph':
                lines.append(self._convert_epigraph(child))
            elif tag == 'stanza':
                lines.append('<div class="stanza">')
                for v in fb2_findall(child, 'v'):
                    lines.append(f'<p class="verse">{self._inline_content(v)}</p>')
                lines.append('</div>')
            elif tag == 'text-author':
                lines.append(f'<p class="text-author">— {self._inline_content(child)}</p>')
            elif tag == 'date':
                lines.append(f'<p class="date">{self._inline_content(child)}</p>')
        lines.append('</div>')
        return '\n'.join(lines)

    def _convert_cite(self, cite):
        """Конвертация цитаты."""
        lines = ['<blockquote class="cite">']
        for child in cite:
            tag = self._local_tag(child)
            if tag == 'p':
                lines.append(f'<p>{self._inline_content(child)}</p>')
            elif tag == 'poem':
                lines.append(self._convert_poem(child))
            elif tag == 'subtitle':
                lines.append(self._convert_subtitle(child))
            elif tag == 'text-author':
                lines.append(f'<p class="text-author">— {self._inline_content(child)}</p>')
            elif tag == 'empty-line':
                lines.append('<p class="empty-line">&#160;</p>')
        lines.append('</blockquote>')
        return '\n'.join(lines)

    def _convert_image(self, image):
        """Конвертация изображения."""
        href = image.get(f'{{{XLINK_NS}}}href', '')
        img_file = self._get_image_filename(href)
        if img_file:
            alt = image.get('alt', '')
            title = image.get('title', '')
            title_attr = f' title="{escape_attr(title)}"' if title else ''
            return f'<div class="image"><img src="{escape_attr(img_file)}" alt="{escape_attr(alt)}"{title_attr}/></div>'
        return ''

    def _convert_table(self, table):
        """Конвертация таблицы."""
        lines = ['<table>']
        for tr in fb2_findall(table, 'tr'):
            lines.append('<tr>')
            for child in tr:
                tag = self._local_tag(child)
                if tag == 'th':
                    colspan = child.get('colspan', '')
                    rowspan = child.get('rowspan', '')
                    attrs = ''
                    if colspan: attrs += f' colspan="{escape_attr(colspan)}"'
                    if rowspan: attrs += f' rowspan="{escape_attr(rowspan)}"'
                    lines.append(f'<th{attrs}>{self._inline_content(child)}</th>')
                elif tag == 'td':
                    colspan = child.get('colspan', '')
                    rowspan = child.get('rowspan', '')
                    attrs = ''
                    if colspan: attrs += f' colspan="{escape_attr(colspan)}"'
                    if rowspan: attrs += f' rowspan="{escape_attr(rowspan)}"'
                    lines.append(f'<td{attrs}>{self._inline_content(child)}</td>')
            lines.append('</tr>')
        lines.append('</table>')
        return '\n'.join(lines)

    def _inline_content(self, element):
        """Конвертация инлайн-содержимого элемента."""
        result = []
        if element.text:
            result.append(self._escape(element.text))
        for child in element:
            tag = self._local_tag(child)
            if tag == 'strong':
                result.append(f'<strong>{self._inline_content(child)}</strong>')
            elif tag == 'emphasis':
                result.append(f'<em>{self._inline_content(child)}</em>')
            elif tag == 'strikethrough':
                result.append(f'<del>{self._inline_content(child)}</del>')
            elif tag == 'sub':
                result.append(f'<sub>{self._inline_content(child)}</sub>')
            elif tag == 'sup':
                result.append(f'<sup>{self._inline_content(child)}</sup>')
            elif tag == 'code':
                result.append(f'<code>{self._inline_content(child)}</code>')
            elif tag == 'style':
                result.append(f'<span>{self._inline_content(child)}</span>')
            elif tag == 'a':
                href = child.get(f'{{{XLINK_NS}}}href', '')
                text = self._inline_content(child)
                if href.startswith('#'):
                    note_id = href[1:]
                    if note_id in self.footnotes:
                        result.append(
                            f'<a epub:type="noteref" href="notes.xhtml#{escape_attr(note_id)}"'
                            f' class="note-ref">{text}</a>'
                        )
                    else:
                        result.append(f'<a href="{escape_attr(href)}">{text}</a>')
                else:
                    result.append(f'<a href="{escape_attr(href)}">{text}</a>')
            elif tag == 'image':
                img_href = child.get(f'{{{XLINK_NS}}}href', '')
                img_file = self._get_image_filename(img_href)
                if img_file:
                    result.append(f'<img src="{escape_attr(img_file)}" alt="" class="inline-image"/>')
                else:
                    result.append(self._inline_content(child))
            if child.tail:
                result.append(self._escape(child.tail))
        return ''.join(result)

    def _local_tag(self, element):
        """Получение локального имени тега без namespace."""
        tag = element.tag
        if '}' in tag:
            return tag.split('}', 1)[1]
        return tag

    def _escape(self, text):
        """HTML-экранирование текста."""
        if not text:
            return ''
        text = text.replace('&', '&amp;')
        text = text.replace('<', '&lt;')
        text = text.replace('>', '&gt;')
        text = text.replace('"', '&quot;')
        return text
