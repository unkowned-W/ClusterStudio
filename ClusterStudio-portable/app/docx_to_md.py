"""Local DOCX text/table extraction for SI; figures need manual inspection."""
from __future__ import annotations
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'

def _text(node):
    parts = []
    for item in node.iter():
        if item.tag == W + 't': parts.append(item.text or '')
        elif item.tag == W + 'tab': parts.append(' ')
        elif item.tag in {W + 'br', W + 'cr'}: parts.append('  \n')
        elif item.tag == A + 'blip': parts.append('[图片：请查看原始 DOCX]')
    return ''.join(parts).strip()

def convert(source: Path, destination: Path) -> Path:
    with zipfile.ZipFile(source) as archive:
        names = archive.namelist()
        if 'word/document.xml' not in names or len(names) > 2000:
            raise ValueError('不是有效的 DOCX 文档')
        info = archive.getinfo('word/document.xml')
        if info.file_size > 30 * 1024 * 1024:
            raise ValueError('DOCX 文本内容过大')
        root = ET.fromstring(archive.read(info))
    body = root.find(W + 'body')
    if body is None: raise ValueError('DOCX 缺少正文')
    lines = []
    for block in body:
        if block.tag == W + 'p':
            value = _text(block)
            if value: lines.append(value)
        elif block.tag == W + 'tbl':
            table_lines = []
            for row in block.findall(W + 'tr'):
                cells = [re.sub(r'\s+', ' ', _text(cell)).replace('|', '\\|') for cell in row.findall(W + 'tc')]
                if cells: table_lines.append('| ' + ' | '.join(cells) + ' |')
            if table_lines: lines.append('\n'.join(table_lines))
    content = '\n\n'.join(lines).strip()
    if not content: raise ValueError('DOCX 没有可提取的文字；请检查是否为扫描图片')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('x', encoding='utf-8') as out: out.write(content + '\n')
    return destination
