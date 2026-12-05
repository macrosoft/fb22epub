"""Публичный API конвертера: convert_fb2_to_epub."""
import os

from .builder import EPUBBuilder
from .covers import attach_custom_cover
from .images import _image_dimensions
from .parsing import FB2Book

def convert_fb2_to_epub(input_path, output_path=None, cover_path=None):
    """
    Конвертирует FB2-файл в EPUB 3.

    cover_path — необязательный путь к своей обложке (PNG, JPEG, AVIF,
    HEIC, WebP...). Если задан, картинка становится обложкой книги
    вместо штатной.
    """
    input_path = str(input_path)
    if output_path is None:
        # splitext убирает расширение; для 'book.fb2.zip' убираем ещё и .fb2
        base = os.path.splitext(input_path)[0]
        if base.lower().endswith('.fb2'):
            base = base[:-4]
        output_path = base + '.epub'

    print(f'Чтение: {input_path}')
    book = FB2Book()
    book.parse(input_path)
    if cover_path:
        attach_custom_cover(book, cover_path)
        binary = book.binaries[book.coverpage_image_id]
        w, h = _image_dimensions(binary[1])
        size_str = f'{w}x{h}, ' if w and h else ''
        print(f'Своя обложка: {cover_path} ({size_str}{binary[0]})')
    print(f'Название: {book.title}')
    print(f'Автор(ы): {", ".join(book.authors)}')
    print(f'Язык: {book.lang}')
    print(f'Секций: {len(book.sections)}')
    print(f'Изображений: {len(book.binaries)}')
    
    builder = EPUBBuilder(book)
    builder.build(output_path)
    return output_path
