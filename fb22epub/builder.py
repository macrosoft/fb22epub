"""Построитель EPUB 3: chapters/manifest/spine/opf/nav/container.

Собирает книгу из секций FB2 в готовый .epub-архив. XHTML/OPF строятся
через xml.etree.ElementTree: экранирование и валидность разметки
обеспечивает сериализация, а не ручная сборка строк.
"""
import re
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

from .constants import (DC_NS, EPUB_NS, OPF_NS, SVG_NS, XLINK_NS,
                        XHTML_NS, XML_NS)
from .images import _image_dimensions
from .parsing import FB2Book, fb2_find, get_text_content
from .utils import NBSP, serialize, x
from .xhtml import FB2ToXHTMLConverter

X = f'{{{XHTML_NS}}}'
OPF = f'{{{OPF_NS}}}'
DC = f'{{{DC_NS}}}'

# Префиксы пространств имён для сериализации документов
XHTML_NAMESPACES = {'': XHTML_NS, 'epub': EPUB_NS, 'svg': SVG_NS, 'xlink': XLINK_NS}
OPF_NAMESPACES = {'': OPF_NS, 'dc': DC_NS}

class EPUBBuilder:
    """Построитель EPUB 3 файла."""
    STYLESHEET = """
body {
    font-family: serif;
    margin: 1em;
    line-height: 1.6;
}
h1, h2, h3, h4, h5, h6 {
    text-align: center;
    margin: 1.5em 0 0.5em 0;
    font-weight: bold;
}
h1 { font-size: 1.8em; }
h2 { font-size: 1.5em; }
h3 { font-size: 1.3em; }
h4 { font-size: 1.1em; }
p {
    text-indent: 1.5em;
    margin: 0.2em 0;
    text-align: justify;
}
p.empty-line {
    text-indent: 0;
    margin: 0.5em 0;
}
.subtitle {
    text-align: center;
    font-style: italic;
}
.epigraph {
    margin: 1em 0 1em 30%;
    font-style: italic;
    font-size: 0.9em;
}
.epigraph p { text-indent: 0; }
.annotation {
    margin: 1em 2em;
    font-style: italic;
    border-left: 3px solid #ccc;
    padding-left: 1em;
}
.annotation p { text-indent: 0; }
.poem { margin: 1em 2em; }
.stanza { margin: 0.5em 0; }
.verse { text-indent: 0; text-align: left; }
blockquote.cite {
    margin: 1em 2em;
    border-left: 3px solid #999;
    padding-left: 1em;
}
blockquote.cite p { text-indent: 0; }
.text-author {
    text-indent: 0;
    text-align: right;
    font-style: italic;
    margin-top: 0.5em;
}
.image {
    text-align: center;
    margin: 1em 0;
}
.image img {
    max-width: 100%;
    max-height: 90vh;
}
.inline-image {
    vertical-align: middle;
    max-height: 1.5em;
}
.title-page {
    text-align: center;
    margin-top: 20%;
}
.title-page h1 {
    font-size: 2em;
    margin-bottom: 0.5em;
}
.title-page .author {
    font-size: 1.3em;
    margin-bottom: 1em;
}
.title-page .series {
    font-style: italic;
    margin-top: 1em;
}
a.note-ref {
    font-size: 0.8em;
    vertical-align: super;
    text-decoration: none;
    color: #0066cc;
}
.footnote {
    margin: 1em 0;
    padding: 0.5em 0;
    border-top: 1px solid #eee;
    font-size: 0.9em;
}
.footnote-title {
    font-weight: bold;
    margin-bottom: 0.3em;
}
table {
    border-collapse: collapse;
    margin: 1em auto;
}
td, th {
    border: 1px solid #999;
    padding: 0.3em 0.5em;
}
th {
    background-color: #f0f0f0;
    font-weight: bold;
}
.date {
    text-indent: 0;
    text-align: right;
    font-style: italic;
}
"""

    MAX_SPLIT_LEVEL = 2  # до какого уровня вложенности секция получает свой файл

    def __init__(self, book: FB2Book):
        self.book = book
        self.converter = FB2ToXHTMLConverter(book)
        # Словари: file, title, content, toc — вложенные записи [{'label','href','children':[...]}]
        self.chapters = []
        self.spine_items = []  # (id, filename)
        self.manifest_items = []  # (id, filename, media_type, properties)
        self.frontmatter_content = []  # блоки XHTML DOM до первой главы
        self.chapter_idx = 1
        self.nav_entries = []  # вложенные записи оглавления: {'label', 'href', 'children': [...]}

    @staticmethod
    def _toc_entry(label, href, children=None):
        """Корневой элемент вложенной записи оглавления."""
        return {'label': label, 'href': href,
                'children': children if children is not None else []}

    def _count_entries(self, entries):
        """Общее число записей (включая вложенные) в списке элементов оглавления."""
        total = 0
        for entry in entries:
            total += 1 + self._count_entries(entry['children'])
        return total

    def build(self, output_path):
        """Построение EPUB-файла."""
        self._prepare_chapters()
        with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as epub:
            # mimetype (без сжатия, первый файл!)
            epub.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
            # META-INF/container.xml
            epub.writestr('META-INF/container.xml', self._build_container())
            # Стили
            epub.writestr('OEBPS/style.css', self.STYLESHEET)
            self.manifest_items.append(('style', 'style.css', 'text/css', ''))
            # Изображения
            self._write_images(epub)
            # Титульная страница
            self._build_title_page(epub)
            # Обложка (если есть)
            self._build_cover_page(epub)
            
            # Frontmatter (вступительные части без заголовков)
            if self.frontmatter_content:
                xhtml = self._wrap_xhtml('', self.frontmatter_content, body_style="margin: 1em;")
                epub.writestr('OEBPS/frontmatter.xhtml', xhtml)

            # Главы
            for chapter in self.chapters:
                xhtml = self._wrap_xhtml(chapter['title'], chapter['content'])
                epub.writestr(f'OEBPS/{chapter["file"]}', xhtml)
                
            # Примечания
            if self.converter.footnotes:
                self._build_notes_page(epub)
                
            # Оглавление (nav)
            nav_content = self._build_nav()
            epub.writestr('OEBPS/nav.xhtml', nav_content)
            self.manifest_items.append(('nav', 'nav.xhtml', 'application/xhtml+xml', 'nav'))
            self.spine_items.append(('nav', 'nav.xhtml'))
            
            # OPF
            epub.writestr('OEBPS/content.opf', self._build_opf())
        toc_items = self._count_entries(self.nav_entries)
        print(f'EPUB создан: {output_path} '
              f'(файлов глав: {len(self.chapters)}, пунктов оглавления: {toc_items})')

    def _smart_trim_inferred_title(self, s, max_chars=60):
        """Красиво обрезать предполагаемый заголовок."""
        if not s:
            return ''
        # Нормализуем пробелы
        s = re.sub(r'[\r\n\t]+', ' ', s)
        s = re.sub(r'\s+', ' ', s).strip()
        if not s:
            return ''
        # Пытаемся взять первое предложение по . ! ?
        m = re.match(r'(.+?[.!?])(?:\s|$)', s)
        cand = m.group(1).strip() if m else s
        # Если первое предложение слишком короткое (< 10 символов) или
        # не заканчивается знаком — можно взять чуть больше, но не навязчиво
        # Обрезаем по символам, не рвём слова
        if len(cand) > max_chars:
            # режем по словам
            words = cand.split()
            res = []
            total = 0
            for w in words:
                if total + len(w) + (1 if res else 0) > max_chars:
                    break
                res.append(w)
                total += len(w) + 1
            cand2 = ' '.join(res).rstrip('.,:;!?')
            cand = cand2 if cand2 else cand[:max_chars].rstrip()
        # Если после всех манипуляций пусто — возвращаем обрезанный по словам оригинал
        if not cand:
            words = s.split()
            res = []
            total = 0
            for w in words:
                if total + len(w) + 1 > max_chars and res:
                    break
                res.append(w)
                total += len(w) + 1
            cand = ' '.join(res)
        return cand.strip()

    def _infer_section_title(self, section):
        """Инферировать заголовок из первого отображаемого текста секции."""
        # Ищем первый отображаемый текстовый элемент в документном порядке
        for child in section:
            tag = self.converter._local_tag(child)
            if tag in ('title', 'section'):
                continue
            if tag in ('empty-line',):
                continue
            if tag == 'image':
                # Изображение не даёт текстового заголовка
                continue
            # Подходящие текстовые блоки
            if tag in ('epigraph', 'p', 'subtitle', 'cite', 'annotation', 'text-author'):
                text = get_text_content(child)
                text = text.strip()
                if text:
                    return self._smart_trim_inferred_title(text)
            # poem — берём первую строку/первый абзац
            if tag == 'poem':
                # poem может содержать stanza/v или p
                text = get_text_content(child)
                text = text.strip()
                if text:
                    return self._smart_trim_inferred_title(text)
            # table, code — пропускаем как не заголовочные
            if tag in ('table', 'code'):
                continue
            # Прочие элементы — пробуем получить текст
            text = get_text_content(child)
            text = text.strip()
            if text:
                return self._smart_trim_inferred_title(text)
        return ''

    def _title_text(self, section):
        """Текст title-элемента секции ('' если собственного заголовка нет)."""
        title_el = fb2_find(section, 'title')
        if title_el is None:
            return ''
        return ' '.join(get_text_content(title_el).split())

    def _section_title(self, section):
        """Нормализованный текст заголовка секции ('' если заголовка нет)."""
        t = self._title_text(section)
        if t:
            return t
        t = self._infer_section_title(section)
        if not t:
            return '***'
        return t

    def _section_has_own_content(self, section):
        """Есть ли у секции собственный текст (помимо заголовка и вложенных секций)."""
        for child in section:
            tag = self.converter._local_tag(child)
            if tag in ('section', 'title', 'empty-line'):
                continue
            if tag == 'image' or get_text_content(child).strip():
                return True
        return False

    def _subtitle_text(self, el):
        """Нормализованный текст <subtitle>."""
        return ' '.join(get_text_content(el).split())

    def _is_chapter_subtitle(self, el):
        """Является ли <subtitle> границей главы, а не разделителем сцен.

        «* * *», «—», «***» — сценические паузы, книгу на них не режем.
        Номера («1», «2») и слова («Благодарности») — это главы.
        """
        text = self._subtitle_text(el)
        if not text:
            return False
        return re.fullmatch(r'[\W_]+', text) is None

    def _has_subtitle_chapters(self, section):
        """Есть ли в секции главы, заданные <subtitle>.

        Условия намеренно строгие: секция без собственного <title> и без
        вложенных <section>, то есть сплошной неозаглавленный текст, где
        единственная разметка глав — <subtitle>. Книги с настоящими
        секциями-главами (azkaban и подобные) при этом не меняются.
        """
        if fb2_find(section, 'title') is not None:
            return False
        for child in section:
            tag = self.converter._local_tag(child)
            if tag == 'section':
                return False
            if tag == 'subtitle' and self._is_chapter_subtitle(child):
                return True
        return False

    def _can_split(self, section, level):
        """Можно ли вынести секцию в отдельный файл главы."""
        if level > self.MAX_SPLIT_LEVEL or level < 2:
            return False
        title = self._section_title(section)
        if not title:
            return False
        # Заголовки вида «1», «2» (письма, тома) — не оглавление, а шум
        if re.fullmatch(r'[\W\d_]+', title):
            return False
        return self._section_has_own_content(section)

    def _is_transparent_part(self, section, level):
        """Является ли секция «частью» без собственного текста (том, книга).

        Такая секция — только заголовок и вложенные секции, при этом все
        вложенные секции уходят в отдельные файлы. Своего файла часть не
        получает (см. _fold_part_files), и уровень вложенности для её глав
        не увеличивается: главы части считаются главами родительской секции.
        Иначе книги вида «роман -> часть -> глава» целиком сливались бы
        в один файл, не проходя по MAX_SPLIT_LEVEL.
        """
        if level + 1 > self.MAX_SPLIT_LEVEL:
            return False
        title = self._title_text(section)
        if not title or re.fullmatch(r'[\W\d_]+', title):
            return False
        if self._section_has_own_content(section):
            return False
        kids = [c for c in section if self.converter._local_tag(c) == 'section']
        if not kids:
            return False
        for kid in kids:
            if not (self._can_split(kid, level + 1)
                    or self._is_transparent_part(kid, level)):
                return False
        return True

    def _fold_part_files(self, section, level):
        """Файлы для «части» без своего файла.

        Заголовок части печатается в начале первой созданной главы и
        связывается из оглавления якорем. Вложенные прозрачные части
        сворачиваются рекурсивно на том же уровне.

        Возвращает вложенную запись оглавления (или None, если у части
        нет заголовка), либо запись страховочной главы, если ничего
        не вынеслось.
        """
        first_idx = len(self.chapters)
        children = []
        for child in section:
            if self.converter._local_tag(child) != 'section':
                continue
            if self._can_split(child, level + 1):
                entry = self._add_section_files(child, level + 1)
                if entry:
                    children.append(entry)
            elif self._is_transparent_part(child, level):
                entry = self._fold_part_files(child, level)
                if entry:
                    children.append(entry)
        if len(self.chapters) == first_idx:
            # Страховка: ничего не вынеслось — выводим секцию целиком главой.
            title = self._section_title(section)
            entry = self._toc_entry(title, None)
            self._add_chapter(title,
                              self.converter.convert_section(section, level),
                              [entry])
            entry['href'] = self.chapters[-1]['file']
            return entry
        title = self._title_text(section)
        if not title:
            return None
        anchor = self.converter.anchor_for(section)
        first = self.chapters[first_idx]
        heading = self.converter._convert_title(fb2_find(section, 'title'),
                                                level, anchor)
        first['content'] = [heading] + first['content']
        return self._toc_entry(title, f"{first['file']}#{anchor}", children)

    def _add_chapter(self, title, content, toc):
        """Регистрация файла главы в chapters/manifest/spine.

        toc — список вложенных записей оглавления (обычно одна).
        Возвращает первую запись (корневую) или None.
        """
        stem = f'chapter_{self.chapter_idx:03d}'
        self.chapter_idx += 1
        self.chapters.append({
            'file': f'{stem}.xhtml',
            'title': title,
            'content': content,
            'toc': toc,
        })
        self.manifest_items.append((stem, f'{stem}.xhtml', 'application/xhtml+xml', ''))
        self.spine_items.append((stem, f'{stem}.xhtml'))
        return toc[0] if toc else None

    def _add_subtitle_files(self, section, level, frontmatter_parts=None):
        """Нарезка плоской секции по <subtitle>-главам: каждая — свой файл.

        Заголовок главы и пункт оглавления — ровно текст <subtitle>,
        без выдуманных подписей. Всё, что идёт до первой главы
        (копирайт, эпиграф, приглашение), остаётся вступлением.
        """
        children = list(section)
        starts = [i for i, child in enumerate(children)
                  if self.converter._local_tag(child) == 'subtitle'
                  and self._is_chapter_subtitle(child)]

        prefix_blocks = []
        preamble = children[:starts[0]]
        if preamble:
            blocks = self.converter._convert_children(preamble, level)
            if frontmatter_parts is not None:
                frontmatter_parts.extend(blocks)
            else:
                # Вложенная секция: вступление приклеивается к первой главе.
                prefix_blocks = blocks

        entries = []
        for n, start in enumerate(starts):
            end = starts[n + 1] if n + 1 < len(starts) else len(children)
            group = children[start:end]
            title = self._subtitle_text(group[0])
            content = [self.converter._convert_subtitle(group[0], level)]
            content.extend(self.converter._convert_children(group[1:], level))
            if n == 0:
                content = prefix_blocks + content
            entry = self._toc_entry(title, None)
            self._add_chapter(title, content, [entry])
            entry['href'] = self.chapters[-1]['file']
            entries.append(entry)
        return entries

    def _inline_entry(self, section, level, chapter_file):
        """Запись оглавления для секции, рендерящейся внутри файла главы.

        Связь указывает на заголовок внутри файла (якорь), вложенные секции
        добавляются как дети записи.
        """
        title = self._section_title(section)
        if not title:
            return None
        # Якорь рендерится только для секций с настоящим <title>; секции с
        # инферированным заголовком ссылаются на файл главы целиком.
        title_el = fb2_find(section, 'title')
        if title_el is not None:
            href = f"{chapter_file}#{self.converter.anchor_for(section)}"
        else:
            href = chapter_file
        children = []
        for kid in section:
            if self.converter._local_tag(kid) != 'section':
                continue
            child_entry = self._inline_entry(kid, level + 1, chapter_file)
            if child_entry:
                children.append(child_entry)
        return self._toc_entry(title, href, children)

    def _add_section_files(self, section, level, frontmatter_parts=None):
        """Файлы для секции и всех вложенных секций, которые уходят в отдельные файлы.

        Возвращает вложенную запись оглавления (dict) либо список записей
        (для плоских секций по <subtitle> — по одной на каждую главу),
        либо None, если раздел не получил оглавления.
        """
        kids = [c for c in section if self.converter._local_tag(c) == 'section']

        # Плоская секция без заголовка: главы помечены <subtitle>.
        if not kids and self._has_subtitle_chapters(section):
            return self._add_subtitle_files(section, level, frontmatter_parts)

        splittable = [c for c in kids if self._can_split(c, level + 1)]
        parts = [c for c in kids if c not in splittable
                 and self._is_transparent_part(c, level)]
        title = self._section_title(section)

        # «Часть» без своего текста (только заголовок + главы) не заслуживает
        # отдельного файла: её заголовок печатается в начале первой главы.
        if (splittable or parts) and len(splittable) + len(parts) == len(kids) \
                and not self._section_has_own_content(section):
            return self._fold_part_files(section, level)

        def split(el, _level):
            if self._can_split(el, _level):
                return True
            if self._is_transparent_part(el, level):
                return True
            return False

        content = self.converter.convert_section(section, level, split)
        if not title:
            title = '***'
        entry = self._toc_entry(title, None)
        self._add_chapter(title, content, [entry])
        file = self.chapters[-1]['file']
        # Якорь рендерится только для секций с настоящим <title>; для
        # секций с инферированным заголовком ссылка ведёт на файл целиком.
        title_el = fb2_find(section, 'title')
        if title_el is not None:
            entry['href'] = f"{file}#{self.converter.anchor_for(section)}"
        else:
            entry['href'] = file

        # Вложенные записи строятся в документном порядке.
        for kid in kids:
            if kid in splittable:
                kid_entry = self._add_section_files(kid, level + 1)
                if kid_entry:
                    entry['children'].append(kid_entry)
            elif kid in parts:
                part_entry = self._fold_part_files(kid, level)
                if part_entry:
                    entry['children'].append(part_entry)
            else:
                inline_entry = self._inline_entry(kid, level + 1, file)
                if inline_entry:
                    entry['children'].append(inline_entry)
        return entry

    def _prepare_chapters(self):
        """Подготовка глав и вложенного оглавления из секций FB2."""
        self.frontmatter_content = []
        self.nav_entries = []
        if not self.book.sections:
            if self.book.body_element is not None:
                content = self.converter.convert_section(self.book.body_element, 1)
                entry = self._toc_entry(self.book.title, None)
                self._add_chapter(self.book.title, content, [entry])
                entry['href'] = self.chapters[-1]['file']
                self.nav_entries.append(entry)
            return

        frontmatter_parts = []
        found_first_title = False

        for section in self.book.sections:
            if fb2_find(section, 'title') is None and not found_first_title \
                    and not self._has_subtitle_chapters(section):
                # Секция без заголовка в самом начале книги (титул, копирайт, аннотация)
                frontmatter_parts.extend(self.converter.convert_section(section, 1))
            else:
                # Вступление следующей за frontmatter секции тоже кладём
                # во frontmatter — но только пока мы в этой зоне книги.
                parts = frontmatter_parts if not found_first_title else None
                found_first_title = True
                entries = self._add_section_files(section, 1, parts)
                if isinstance(entries, list):
                    self.nav_entries.extend(entries)
                elif entries:
                    self.nav_entries.append(entries)

        if not self.chapters and frontmatter_parts:
            # Если вообще нет заголовков, делаем всё одной главой.
            # frontmatter_parts — уже плоский список блоков.
            entry = self._toc_entry(self.book.title, None)
            self._add_chapter(self.book.title, frontmatter_parts, [entry])
            entry['href'] = self.chapters[-1]['file']
            self.nav_entries.append(entry)
        elif frontmatter_parts:
            self.frontmatter_content = frontmatter_parts
            self.manifest_items.insert(0, ('frontmatter', 'frontmatter.xhtml', 'application/xhtml+xml', ''))
            self.spine_items.insert(0, ('frontmatter', 'frontmatter.xhtml'))

    def _write_images(self, epub):
        """Запись изображений в EPUB."""
        for binary_id, (content_type, data) in self.book.binaries.items():
            filename = self.converter.image_files.get(binary_id, '')
            if filename:
                epub.writestr(f'OEBPS/{filename}', data)
                item_id = re.sub(r'[^\w]', '_', binary_id)
                properties = ''
                if binary_id == self.book.coverpage_image_id:
                    properties = 'cover-image'
                self.manifest_items.append(
                    (f'img_{item_id}', filename, content_type, properties)
                )

    def _build_cover_page(self, epub):
        """Построение страницы с обложкой."""
        if not self.book.coverpage_image_id:
            return
        img_file = self.converter.image_files.get(self.book.coverpage_image_id, '')
        if not img_file:
            return

        # Размеры берём из бинарника, чтобы SVG сохранил пропорции картинки.
        binary = self.book.binaries.get(self.book.coverpage_image_id)
        width, height = _image_dimensions(binary[1]) if binary else (None, None)
        if not width or not height:
            width, height = (600, 900)  # резервная книжная пропорция

        # Обложка вписывается в страницу целиком без искажения через SVG.
        # SVG знает собственные пропорции (viewBox), поэтому ридер никогда
        # не растянет картинку по горизонтали при малой высоте.
        svg = ET.Element(f'{{{SVG_NS}}}svg', {
            'version': '1.1',
            'width': '100%',
            'height': '100%',
            'viewBox': f'0 0 {width} {height}',
            'preserveAspectRatio': 'xMidYMid meet',
        })
        ET.SubElement(svg, f'{{{SVG_NS}}}image', {
            'width': str(width),
            'height': str(height),
            f'{{{XLINK_NS}}}href': img_file,
        })

        xhtml = self._wrap_xhtml('Cover', [svg], body_style="margin: 0; padding: 0;")
        epub.writestr('OEBPS/cover.xhtml', xhtml)
        self.manifest_items.insert(0, ('cover', 'cover.xhtml', 'application/xhtml+xml', ''))
        self.spine_items.insert(0, ('cover', 'cover.xhtml'))

    def _build_title_page(self, epub):
        """Построение титульной страницы."""
        div = x('div', {'class': 'title-page'})
        for author in self.book.authors:
            div.append(x('p', {'class': 'author'}, text=author))
        div.append(x('h1', text=self.book.title))
        if self.book.series_name:
            series_text = self.book.series_name
            if self.book.series_number:
                series_text += f' #{self.book.series_number}'
            div.append(x('p', {'class': 'series'}, text=series_text))
        if self.book.annotation is not None:
            annotation = x('div', {'class': 'annotation'})
            for child in self.book.annotation:
                tag = self.converter._local_tag(child)
                if tag == 'p':
                    annotation.append(self.converter._plain_p(child))
                elif tag == 'empty-line':
                    annotation.append(x('p', {'class': 'empty-line'}, text=NBSP))
            div.append(annotation)
        xhtml = self._wrap_xhtml('Title', [div])
        epub.writestr('OEBPS/title.xhtml', xhtml)
        self.manifest_items.insert(0, ('title_page', 'title.xhtml', 'application/xhtml+xml', ''))
        self.spine_items.insert(0, ('title_page', 'title.xhtml'))

    def _build_notes_page(self, epub):
        """Построение страницы примечаний."""
        section = x('section', {f'{{{EPUB_NS}}}type': 'endnotes'})
        section.append(x('h1', text='Примечания'))
        for note_id, note_section in self.converter.footnotes.items():
            aside = x('aside', {f'{{{EPUB_NS}}}type': 'footnote',
                                'id': note_id, 'class': 'footnote'})
            for child in note_section:
                tag = self.converter._local_tag(child)
                if tag == 'title':
                    aside.append(x('p', {'class': 'footnote-title'},
                                   text=get_text_content(child).strip()))
                elif tag == 'p':
                    aside.append(self.converter._plain_p(child))
                elif tag == 'empty-line':
                    aside.append(x('p', {'class': 'empty-line'}, text=NBSP))
            section.append(aside)
        xhtml = self._wrap_xhtml('Примечания', [section])
        epub.writestr('OEBPS/notes.xhtml', xhtml)
        self.manifest_items.append(('notes', 'notes.xhtml', 'application/xhtml+xml', ''))
        self.spine_items.append(('notes', 'notes.xhtml'))

    def _build_container(self):
        """Построение container.xml."""
        return '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles>
<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
</rootfiles>
</container>'''

    def _build_opf(self):
        """Построение content.opf."""
        now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

        package = ET.Element(f'{OPF}package', {
            'version': '3.0',
            'unique-identifier': 'BookId',
        })

        # Metadata
        metadata = ET.SubElement(package, f'{OPF}metadata')
        ET.SubElement(metadata, f'{DC}identifier', {'id': 'BookId'}).text = \
            f'urn:uuid:{self.book.book_id}'
        ET.SubElement(metadata, f'{DC}title').text = self.book.title
        ET.SubElement(metadata, f'{DC}language').text = self.book.lang
        for author in self.book.authors:
            ET.SubElement(metadata, f'{DC}creator').text = author
        if self.book.date:
            ET.SubElement(metadata, f'{DC}date').text = self.book.date
        if self.book.publisher:
            ET.SubElement(metadata, f'{DC}publisher').text = self.book.publisher
        if self.book.isbn:
            ET.SubElement(metadata, f'{DC}identifier').text = f'isbn:{self.book.isbn}'
        for genre in self.book.genres:
            ET.SubElement(metadata, f'{DC}subject').text = genre
        ET.SubElement(metadata, f'{OPF}meta', {'property': 'dcterms:modified'}).text = now
        if self.book.series_name:
            ET.SubElement(metadata, f'{OPF}meta',
                          {'property': 'belongs-to-collection'}).text = self.book.series_name
            ET.SubElement(metadata, f'{OPF}meta', {'property': 'collection-type'}).text = 'series'
        if self.book.series_number:
            ET.SubElement(metadata, f'{OPF}meta',
                          {'property': 'group-position'}).text = self.book.series_number

        # Manifest
        manifest = ET.SubElement(package, f'{OPF}manifest')
        for item_id, filename, media_type, properties in self.manifest_items:
            attrib = {'id': item_id, 'href': filename, 'media-type': media_type}
            if properties:
                attrib['properties'] = properties
            ET.SubElement(manifest, f'{OPF}item', attrib)

        # Spine
        spine = ET.SubElement(package, f'{OPF}spine')
        for item_id, _filename in self.spine_items:
            ET.SubElement(spine, f'{OPF}itemref', {'idref': item_id})

        return serialize(package, OPF_NAMESPACES)

    def _build_nav(self):
        """Построение навигационного документа (nav.xhtml).

        Оглавление вложенное: пункты глав и вложенные секции (части, главы
        под частью, подглавы внутри файла) отображаются как <ol> внутри
        <li>, пункты без отдельного файла связываются якорем внутри главы.
        """
        html = x('html')
        head = ET.SubElement(html, f'{X}head')
        ET.SubElement(head, f'{X}meta', {'charset': 'UTF-8'})
        ET.SubElement(head, f'{X}title').text = 'Содержание'
        ET.SubElement(head, f'{X}link', {
            'rel': 'stylesheet', 'type': 'text/css', 'href': 'style.css'})

        body = ET.SubElement(html, f'{X}body')
        nav = ET.SubElement(body, f'{X}nav', {
            'id': 'toc',
            f'{{{EPUB_NS}}}type': 'toc',
        })
        ET.SubElement(nav, f'{X}h1').text = 'Содержание'

        toc_list = ET.SubElement(nav, f'{X}ol')
        self._nav_items(toc_list, self.nav_entries)
        if self.converter.footnotes:
            li = ET.SubElement(toc_list, f'{X}li')
            ET.SubElement(li, f'{X}a', {'href': 'notes.xhtml'}).text = 'Примечания'

        return serialize(html, XHTML_NAMESPACES, doctype='<!DOCTYPE html>')

    def _nav_items(self, parent, entries):
        """Рекурсивно добавляет записи оглавления как <li>/<ol> в <parent>."""
        for entry in entries:
            li = ET.SubElement(parent, f'{X}li')
            target = entry['href'] or ''
            if target:
                ET.SubElement(li, f'{X}a', {'href': target}).text = entry['label']
            else:
                li.text = entry['label']
            if entry['children']:
                self._nav_items(ET.SubElement(li, f'{X}ol'), entry['children'])

    def _wrap_xhtml(self, title, content, body_style=""):
        """Обёртка блоков XHTML DOM в полный XHTML-документ."""
        html = x('html')
        html.set(f'{{{XML_NS}}}lang', self.book.lang)
        head = ET.SubElement(html, f'{X}head')
        ET.SubElement(head, f'{X}meta', {'charset': 'UTF-8'})
        ET.SubElement(head, f'{X}title').text = title
        ET.SubElement(head, f'{X}link', {
            'rel': 'stylesheet', 'type': 'text/css', 'href': 'style.css'})
        body = ET.SubElement(html, f'{X}body')
        if body_style:
            body.set('style', body_style)
        for block in content:
            body.append(block)
        return serialize(html, XHTML_NAMESPACES, doctype='<!DOCTYPE html>')

