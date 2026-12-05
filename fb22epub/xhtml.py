"""Конвертация элементов FB2 в XHTML-элементы (xml.etree.ElementTree).

Инлайн/блочный конвертер с сохранением порядка документа. Экранирование
текста и значений атрибутов обеспечивает ElementTree при сериализации,
поэтому ручное экранирование в этом модуле не используется.
"""
import mimetypes
import re

from .constants import EPUB_NS, XLINK_NS
from .parsing import FB2Book, fb2_find, fb2_findall, get_text_content
from .utils import NBSP, x

# Инлайн-теги FB2 -> теги XHTML
INLINE_TAGS = {
    'strong': 'strong',
    'emphasis': 'em',
    'strikethrough': 'del',
    'sub': 'sub',
    'sup': 'sup',
    'code': 'code',
    'style': 'span',
}


class FB2ToXHTMLConverter:
    """Конвертер элементов FB2 в XHTML-элементы."""

    def __init__(self, book: FB2Book):
        self.book = book
        self.footnotes = {}  # id -> секция примечания
        self.image_files = {}  # id -> filename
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
        """Конвертация секции FB2 в список XHTML-блоков.

        split — необязательный колбэк (el, level) -> bool. Если он возвращает
        True для вложенной секции, она не попадает в этот файл: вызывающий
        код берёт её на себя (отдельный файл главы).
        """
        blocks = []

        # Заголовок секции
        title_el = fb2_find(section, 'title')
        if title_el is not None:
            blocks.append(self._convert_title(title_el, level, self.anchor_for(section)))

        blocks.extend(self._convert_children(list(section), level, split))
        return blocks

    def _convert_children(self, children, level=1, split=None):
        """Конвертация списка элементов FB2 в список XHTML-блоков.

        Порядок документа сохраняется. Используется и для содержимого
        секции целиком, и для произвольной группы её детей — например,
        куска между двумя <subtitle>-главами.
        """
        blocks = []
        for child in children:
            tag = self._local_tag(child)
            if tag == 'title':
                continue
            elif tag == 'epigraph':
                blocks.append(self._convert_epigraph(child))
            elif tag == 'annotation':
                blocks.append(self._convert_annotation(child))
            elif tag == 'image':
                # Блочные картинки вставляются в документном порядке,
                # а не поднимаются в начало секции.
                block = self._convert_image(child)
                if block is not None:
                    blocks.append(block)
            elif tag == 'section':
                if split is not None and split(child, level + 1):
                    continue
                blocks.extend(self.convert_section(child, level + 1))
            elif tag == 'p':
                blocks.append(self._convert_p(child))
            elif tag == 'poem':
                blocks.append(self._convert_poem(child))
            elif tag == 'cite':
                blocks.append(self._convert_cite(child))
            elif tag == 'subtitle':
                blocks.append(self._convert_subtitle(child))
            elif tag == 'empty-line':
                blocks.append(x('p', {'class': 'empty-line'}, text=NBSP))
            elif tag == 'table':
                blocks.append(self._convert_table(child))
            elif tag == 'code':
                pre = x('pre')
                pre.append(x('code', text=get_text_content(child)))
                blocks.append(pre)
            else:
                # Попытка обработать как параграф
                text = get_text_content(child)
                if text.strip():
                    blocks.append(x('p', text=text))
        return blocks

    def _convert_title(self, title_el, level=1, anchor=''):
        """Конвертация заголовка."""
        h = x(f'h{min(level, 6)}')
        if anchor:
            h.set('id', anchor)
        parts = []
        for child in title_el:
            tag = self._local_tag(child)
            if tag == 'p':
                parts.append(child)
            elif tag == 'empty-line':
                parts.append(None)
        if parts:
            for i, child in enumerate(parts):
                if i:
                    h.append(x('br'))
                if child is not None:
                    self._append_inline(h, child)
        else:
            h.text = get_text_content(title_el).strip()
        return h

    def _convert_subtitle(self, el, level=None):
        """Конвертация подзаголовка.

        level задаётся только когда <subtitle> — это заголовок отдельной
        главы-файла: такой подзаголовок становится h1/h2, а не h4.
        """
        h = x(f'h{min(level, 6) if level else 4}', {'class': 'subtitle'})
        self._append_inline(h, el)
        return h

    def _convert_epigraph(self, epigraph):
        """Конвертация эпиграфа."""
        div = x('div', {'class': 'epigraph'})
        for child in epigraph:
            tag = self._local_tag(child)
            if tag == 'p':
                div.append(self._plain_p(child))
            elif tag == 'poem':
                div.append(self._convert_poem(child))
            elif tag == 'cite':
                div.append(self._convert_cite(child))
            elif tag == 'text-author':
                div.append(self._text_author_p(child))
            elif tag == 'empty-line':
                div.append(x('p', {'class': 'empty-line'}, text=NBSP))
        return div

    def _convert_annotation(self, annotation):
        """Конвертация аннотации."""
        div = x('div', {'class': 'annotation'})
        for child in annotation:
            tag = self._local_tag(child)
            if tag == 'p':
                div.append(self._plain_p(child))
            elif tag == 'poem':
                div.append(self._convert_poem(child))
            elif tag == 'cite':
                div.append(self._convert_cite(child))
            elif tag == 'subtitle':
                div.append(self._convert_subtitle(child))
            elif tag == 'empty-line':
                div.append(x('p', {'class': 'empty-line'}, text=NBSP))
        return div

    def _convert_p(self, p_el):
        """Конвертация параграфа (с сохранением id, если был)."""
        p = x('p')
        p_id = p_el.get('id', '')
        if p_id:
            p.set('id', p_id)
        self._append_inline(p, p_el)
        return p

    def _plain_p(self, p_el):
        """Параграф без id: инлайн-содержимое в <p>."""
        p = x('p')
        self._append_inline(p, p_el)
        return p

    def _text_author_p(self, child):
        """<p class="text-author">— …</p> для text-author внутри блоков."""
        p = x('p', {'class': 'text-author'})
        p.text = '— '
        self._append_inline(p, child)
        return p

    def _convert_poem(self, poem):
        """Конвертация стихотворения."""
        div = x('div', {'class': 'poem'})
        for child in poem:
            tag = self._local_tag(child)
            if tag == 'title':
                div.append(self._convert_title(child, 4))
            elif tag == 'epigraph':
                div.append(self._convert_epigraph(child))
            elif tag == 'stanza':
                stanza = x('div', {'class': 'stanza'})
                for v in fb2_findall(child, 'v'):
                    verse = x('p', {'class': 'verse'})
                    self._append_inline(verse, v)
                    stanza.append(verse)
                div.append(stanza)
            elif tag == 'text-author':
                div.append(self._text_author_p(child))
            elif tag == 'date':
                p = x('p', {'class': 'date'})
                self._append_inline(p, child)
                div.append(p)
        return div

    def _convert_cite(self, cite):
        """Конвертация цитаты."""
        blockquote = x('blockquote', {'class': 'cite'})
        for child in cite:
            tag = self._local_tag(child)
            if tag == 'p':
                blockquote.append(self._plain_p(child))
            elif tag == 'poem':
                blockquote.append(self._convert_poem(child))
            elif tag == 'subtitle':
                blockquote.append(self._convert_subtitle(child))
            elif tag == 'text-author':
                blockquote.append(self._text_author_p(child))
            elif tag == 'empty-line':
                blockquote.append(x('p', {'class': 'empty-line'}, text=NBSP))
        return blockquote

    def _convert_image(self, image):
        """Конвертация изображения или None, если бинарник не найден."""
        href = image.get(f'{{{XLINK_NS}}}href', '')
        img_file = self._get_image_filename(href)
        if not img_file:
            return None
        img = x('img', {'src': img_file, 'alt': image.get('alt', '')})
        title = image.get('title', '')
        if title:
            img.set('title', title)
        div = x('div', {'class': 'image'})
        div.append(img)
        return div

    @staticmethod
    def _span_attrs(cell):
        """colspan/rowspan-атрибуты ячейки таблицы."""
        attrs = {}
        colspan = cell.get('colspan', '')
        rowspan = cell.get('rowspan', '')
        if colspan:
            attrs['colspan'] = colspan
        if rowspan:
            attrs['rowspan'] = rowspan
        return attrs

    def _convert_table(self, table):
        """Конвертация таблицы."""
        tbl = x('table')
        for tr in fb2_findall(table, 'tr'):
            row = x('tr')
            for child in tr:
                tag = self._local_tag(child)
                if tag in ('th', 'td'):
                    cell = x(tag, self._span_attrs(child))
                    self._append_inline(cell, child)
                    row.append(cell)
            tbl.append(row)
        return tbl

    def _append_inline(self, parent, element):
        """Добавляет инлайн-содержимое FB2-элемента в XHTML-элемент parent.

        Смешанный контент (текст + дети) сохраняется через text/tail —
        в таком виде ElementTree и сериализует порядок узлов и символов.
        """
        if element.text:
            parent.text = (parent.text or '') + element.text
        for child in element:
            tag = self._local_tag(child)
            if tag == 'image':
                img_href = child.get(f'{{{XLINK_NS}}}href', '')
                img_file = self._get_image_filename(img_href)
                if img_file:
                    parent.append(x('img', {'src': img_file, 'alt': '',
                                            'class': 'inline-image'}))
                else:
                    # Картинка без бинарника: показываем её инлайн-содержимое
                    self._append_inline(parent, child)
            else:
                node = self._inline_element(tag, child)
                if node is not None:
                    parent.append(node)
            if child.tail:
                if len(parent):
                    last = parent[-1]
                    last.tail = (last.tail or '') + child.tail
                else:
                    parent.text = (parent.text or '') + child.tail

    def _inline_element(self, tag, child):
        """XHTML-элемент для инлайн-тега FB2 или None, если тег неизвестен."""
        if tag in INLINE_TAGS:
            el = x(INLINE_TAGS[tag])
            self._append_inline(el, child)
            return el
        if tag == 'a':
            href = child.get(f'{{{XLINK_NS}}}href', '')
            if href.startswith('#') and href[1:] in self.footnotes:
                attrib = {
                    'href': f'notes.xhtml#{href[1:]}',
                    f'{{{EPUB_NS}}}type': 'noteref',
                    'class': 'note-ref',
                }
            else:
                attrib = {'href': href}
            a = x('a', attrib)
            self._append_inline(a, child)
            return a
        return None

    def _local_tag(self, element):
        """Получение локального имени тега без namespace."""
        tag = element.tag
        if isinstance(tag, str) and '}' in tag:
            return tag.split('}', 1)[1]
        return tag