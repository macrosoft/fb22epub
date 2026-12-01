"""Обложки: проверка наличия, замена штатной собственной картинкой."""
from .constants import XLINK_NS
from .images import load_cover_image
from .parsing import _read_fb2_root, fb2_find, fb2_findall

def attach_custom_cover(book, cover_path):
    """Ставит указанную картинку обложкой книги, заменяя штатную."""
    data, content_type = load_cover_image(cover_path)
    old_id = book.coverpage_image_id

    cover_id = 'custom-cover'
    n = 1
    while cover_id in book.binaries:
        n += 1
        cover_id = f'custom-cover{n}'
    book.binaries[cover_id] = (content_type, data)

    # Старый файл обложки больше не нужен, если на него нет ссылок в тексте
    if old_id and old_id != cover_id and old_id in book.binaries:
        referenced = set()
        for body in [book.body_element] + list(book.extra_bodies):
            if body is None:
                continue
            for el in body.iter():
                href = el.get(f'{{{XLINK_NS}}}href', '')
                if href.startswith('#'):
                    referenced.add(href[1:])
        if old_id not in referenced:
            del book.binaries[old_id]

    book.coverpage_image_id = cover_id

def has_cover(filepath):
    """Есть ли у книги обложка (coverpage/image со ссылкой на существующий binary)."""
    try:
        root = _read_fb2_root(filepath)
    except Exception:
        return False
    coverpage = fb2_find(root, 'description/title-info/coverpage')
    if coverpage is None:
        return False
    image = fb2_find(coverpage, 'image')
    if image is None:
        return False
    href = image.get(f'{{{XLINK_NS}}}href', '')
    if href.startswith('#'):
        href = href[1:]
    if not href:
        return False
    for binary in fb2_findall(root, 'binary'):
        if binary.get('id', '') == href and (binary.text or '').strip():
            return True
    return False
