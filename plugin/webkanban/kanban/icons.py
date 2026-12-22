"""Read project SVG geometry from the installed desktop app."""

import json
import os
import re
import struct
from pathlib import Path
from xml.etree import ElementTree as ET


NAMES = {
    'folder':'folder', 'currency-dollar':'dollar', 'graduation-cap':'graduation-cap',
    'edit':'pencil', 'writing':'pen-tip', 'function':'braces', 'terminal':'terminal',
    'music':'music-note', 'popcorn':'popcorn', 'customize':'paintbrush-on-pencil',
    'palette':'paint-palette', 'stethoscope':'stethoscope', 'health':'health',
    'lotus':'lotus', 'suitcase':'suitcase', 'bar-chart':'bar-chart',
    'kettlebell':'kettlebell', 'dumbbell':'dumbbell', 'logs':'notebook',
    'scale':'balance-scale', 'desk-globe':'desk-globe', 'globe':'globe',
    'wrench':'wrench', 'paw':'paw', 'flask':'flask', 'brain':'brain',
    'heart':'heart', 'plant':'plant',
}


def safe_svg(body):
    if len(body) > 100000 or '<!' in body:
        return None
    try:
        root = ET.fromstring('<svg viewBox="0 0 16 16" fill="none">' + body + '</svg>')
    except ET.ParseError:
        return None
    tags = {'svg','path','g','circle','rect','ellipse','polygon','polyline','line'}
    attrs = {'viewBox','d','fill','fill-rule','clip-rule','stroke','stroke-width','stroke-linecap',
             'stroke-linejoin','opacity','fill-opacity','cx','cy','r','rx','ry','x','y','x1','x2','y1','y2',
             'width','height','points','transform'}
    for node in root.iter():
        if node.tag not in tags or any(k not in attrs for k in node.attrib):
            return None
        for key, value in node.attrib.items():
            if key in ('fill','stroke') and value not in ('none','currentColor'):
                return None
            if any(part in value.lower() for part in ('url','javascript','data:')):
                return None
    return ET.tostring(root, encoding='unicode')


# Use the packaged Lucide icons only for missing project and column markers.
FALLBACK_ICONS = json.loads(Path(__file__).with_name('fallback-icons.json').read_text(encoding='utf-8'))


class NativeIcons:
    def __init__(self, path=None):
        paths = [Path('/Applications/ChatGPT.app/Contents/Resources/app.asar'),
                 Path('/Applications/Codex.app/Contents/Resources/app.asar')]
        configured = os.environ.get('WEBKANBAN_CODEX_ASAR')
        self.path = path or (Path(configured) if configured else next((p for p in paths if p.exists()), paths[0]))
        self.stamp = None
        self.icons = {}

    def get(self, name):
        try:
            stat = self.path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if stamp != self.stamp:
                self.stamp = stamp
                self.icons = self.load()
        except (OSError, ValueError, KeyError, struct.error):
            self.icons = {}
        return self.icons.get(name) or FALLBACK_ICONS.get(name)

    def load(self):
        icons = {}
        with self.path.open('rb') as file:
            header = struct.unpack('<4I', file.read(16))
            if header[3] > 32 * 1024 * 1024:
                return icons
            archive = json.loads(file.read(header[3]))
            assets = archive['files']['webview']['files']['assets']['files']
            for prefix in ('app-shared-', 'app-initial-'):
                name = next((n for n in assets if n.startswith(prefix) and n.endswith('.js')), None)
                if not name:
                    continue
                entry = assets[name]
                if entry['size'] > 80 * 1024 * 1024:
                    continue
                file.seek(8 + header[1] + int(entry['offset']))
                text = file.read(entry['size']).decode('utf-8')
                if prefix == 'app-shared-':
                    wanted = {value + '-light-16': key for key,value in NAMES.items()}
                    wanted.update({'pull-request-open-light-16':'pr-open', 'pull-request-closed-light-16':'pr-closed', 'pull-request-merged-light-16':'pr-merged'})
                    pattern = r'name:`(' + '|'.join(re.escape(n) for n in wanted) + r')`,canvas:.*?body:`([^`]*)`'
                    for match in re.finditer(pattern, text):
                        svg = safe_svg(match[2])
                        if svg:
                            icons[wanted[match[1]]] = svg
                else:
                    # These two project markers still use legacy path assets.
                    for key in ('book','plane'):
                        registry = re.search(r'\b'+key+r':\{legacy:(\w+)',text)
                        start = re.search(r'\b'+registry[1]+r'=e=>',text) if registry else None
                        if not start:
                            continue
                        end = text.find('var ',start.end())
                        fragment = text[start.start():end if end != -1 else start.start()+20000]
                        paths = re.findall(r'`path`,\{([^}]+)\}', fragment)
                        body = ''
                        for path in paths:
                            attrs = dict(re.findall(r'(\w+):`([^`]*)`', path))
                            if 'd' in attrs:
                                element = ET.Element('path', {'d':attrs['d'],'fill':'currentColor'})
                                for source,target in (('fillRule','fill-rule'),('clipRule','clip-rule')):
                                    if source in attrs:
                                        element.set(target,attrs[source])
                                body += ET.tostring(element,encoding='unicode')
                        if body and (svg := safe_svg(body)):
                            icons[key] = svg
        return icons
