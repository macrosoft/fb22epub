"""Парсинг FB2: чтение исходника, поиск элементов, сбор метаданных и секций.

FB2_NS/XLINK_NS из constants, поиск с namespace через fb2_find/fb2_findall.
"""
import base64
import uuid
import zipfile
from xml.etree import ElementTree as ET

from .constants import FB2_NS, XLINK_NS
from .images import _image_quality

def _read_fb2_root(filepath):
    """Читает FB2 (или .zip с FB2 внутри) и возвращает корень XML."""
    filepath = str(filepath)
    if filepath.lower().endswith('.zip'):
        with zipfile.ZipFile(filepath, 'r') as z:
            for name in z.namelist():
                if name.lower().endswith('.fb2'):
                    data = z.read(name)
                    break
            else:
                data = z.read(z.namelist()[0])
        return ET.fromstring(data)
    return ET.parse(filepath).getroot()

def fb2_find(element, path):
    """Поиск элемента с учётом пространства имён FB2."""
    parts = path.split('/')
    ns_path = '/'.join(f'{{{FB2_NS}}}{p}' if not p.startswith('{') else p for p in parts)
    return element.find(ns_path)

def fb2_findall(element, path):
    """Поиск всех элементов с учётом пространства имён FB2."""
    parts = path.split('/')
    ns_path = '/'.join(f'{{{FB2_NS}}}{p}' if not p.startswith('{') else p for p in parts)
    return element.findall(ns_path)

def fb2_findtext(element, path, default=''):
    """Получение текста элемента с учётом пространства имён FB2."""
    el = fb2_find(element, path)
    if el is not None:
        return (el.text or '').strip()
    return default

def get_text_content(element):
    """Рекурсивно извлекает весь текст из элемента."""
    texts = []
    if element.text:
        texts.append(element.text)
    for child in element:
        texts.append(get_text_content(child))
        if child.tail:
            texts.append(child.tail)
    return ''.join(texts)

class FB2Book:
    """Парсер FB2-файла."""
    def __init__(self):
        self.title = ''
        self.authors = []
        self.lang = 'ru'
        self.book_id = ''
        self.genres = []
        self.annotation = None
        self.date = ''
        self.publisher = ''
        self.year = ''
        self.isbn = ''
        self.series_name = ''
        self.series_number = ''
        self.coverpage_image_id = ''
        self.sections = []
        self.binaries = {}  # id -> (content_type, data_bytes)
        self.epigraphs = []
        self.body_element = None
        self.extra_bodies = []  # notes и т.д.

    def parse(self, filepath):
        """Парсинг FB2-файла."""
        root = _read_fb2_root(filepath)
        self._parse_description(root)
        self._parse_bodies(root)
        self._parse_binaries(root)

    def _parse_description(self, root):
        """Парсинг метаданных книги."""
        desc = fb2_find(root, 'description')
        if desc is None:
            return

        # title-info
        title_info = fb2_find(desc, 'title-info')
        if title_info is not None:
            self.title = fb2_findtext(title_info, 'book-title') or 'Untitled'
            
            # Авторы
            for author_el in fb2_findall(title_info, 'author'):
                first = fb2_findtext(author_el, 'first-name')
                middle = fb2_findtext(author_el, 'middle-name')
                last = fb2_findtext(author_el, 'last-name')
                nickname = fb2_findtext(author_el, 'nickname')
                parts = [p for p in [first, middle, last] if p]
                name = ' '.join(parts) if parts else nickname or 'Unknown'
                self.authors.append(name)
            
            if not self.authors:
                self.authors = ['Unknown']
            self.lang = fb2_findtext(title_info, 'lang') or 'ru'

            # Жанры
            for genre_el in fb2_findall(title_info, 'genre'):
                if genre_el.text:
                    self.genres.append(genre_el.text.strip())

            # Аннотация
            self.annotation = fb2_find(title_info, 'annotation')

            # Дата
            date_el = fb2_find(title_info, 'date')
            if date_el is not None:
                self.date = date_el.get('value', '') or (date_el.text or '').strip()

            # Обложка
            coverpage = fb2_find(title_info, 'coverpage')
            if coverpage is not None:
                image = fb2_find(coverpage, 'image')
                if image is not None:
                    href = image.get(f'{{{XLINK_NS}}}href', '')
                    if href.startswith('#'):
                        href = href[1:]
                    self.coverpage_image_id = href

            # Серия
            sequence = fb2_find(title_info, 'sequence')
            if sequence is not None:
                self.series_name = sequence.get('name', '')
                self.series_number = sequence.get('number', '')

        # publish-info
        publish_info = fb2_find(desc, 'publish-info')
        if publish_info is not None:
            self.publisher = fb2_findtext(publish_info, 'publisher')
            self.year = fb2_findtext(publish_info, 'year')
            self.isbn = fb2_findtext(publish_info, 'isbn')

        # document-info — id
        doc_info = fb2_find(desc, 'document-info')
        if doc_info is not None:
            self.book_id = fb2_findtext(doc_info, 'id')
        if not self.book_id:
            self.book_id = str(uuid.uuid4())

    def _parse_bodies(self, root):
        """Парсинг тел книги."""
        bodies = fb2_findall(root, 'body')
        for i, body in enumerate(bodies):
            body_name = body.get('name', '')
            if i == 0 and not body_name:
                self.body_element = body
                # Эпиграфы на уровне body
                for epigraph in fb2_findall(body, 'epigraph'):
                    self.epigraphs.append(epigraph)
                # Секции
                for section in fb2_findall(body, 'section'):
                    self.sections.append(section)
            else:
                self.extra_bodies.append(body)

    def _parse_binaries(self, root):
        """Парсинг бинарных данных (изображения).

        При дублирующемся id оставляем лучшую по качеству картинку,
        чтобы плохая копия не перетирала хорошую.
        """
        for binary in fb2_findall(root, 'binary'):
            binary_id = binary.get('id', '')
            content_type = binary.get('content-type', 'application/octet-stream')
            if not binary.text:
                continue
            data = base64.b64decode(binary.text.strip())
            old = self.binaries.get(binary_id)
            if old is not None and _image_quality(data) < _image_quality(old[1]):
                continue
            self.binaries[binary_id] = (content_type, data)
