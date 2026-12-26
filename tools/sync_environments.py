"""Run with python tools/sync_environments.py /path/to/open-brush."""

import json
import re
import sys
from pathlib import Path


def vectors(text, field):
    for row in re.findall(rf'{field}: {{([^}}]+)}}', text):
        yield [float(item.split(':')[1]) for item in row.split(',')]


def scalar(text, field):
    return float(re.search(rf'{field}: (.+)', text)[1])


def preset(path):
    text = path.read_text()
    guid = re.search(r'm_storage: (.+)', text)[1]

    def color32(field):
        return [round(255 * c) for c in next(vectors(text, field))]

    lights = {'Ambient': color32('m_AmbientColor')}
    for entry in text.split('  - m_Color:')[1:]:
        assert scalar(entry, 'm_Type') == 1  # Directional
        key = 'Shadow' if scalar(entry, 'm_ShadowsEnabled') else 'NoShadow'
        intensity = scalar(entry, 'm_Intensity')
        color = next(vectors('m_Color:' + entry, 'm_Color'))
        lights[key] = dict(Orientation=next(vectors(entry, 'm_Rotation')),
                           Color=[round(c * intensity, 8) for c in color[:3]])
    environment = dict(GradientColors=[color32('m_SkyboxColorA'), color32('m_SkyboxColorB')],
                       FogColor=color32('m_FogColor'),
                       FogDensity=scalar(text, 'm_FogDensity') if scalar(text, 'm_FogEnabled') else 0,
                       ReflectionIntensity=scalar(text, 'm_ReflectionIntensity'))
    return guid, dict(Name=path.stem, Lights=lights, Environment=environment)


if __name__ == '__main__':
    folder = Path(sys.argv[1]) / 'Assets/Resources/Environments'
    presets = dict(preset(path) for path in sorted(folder.glob('*/*.asset')))
    if not presets:
        raise SystemExit(f"No environment assets under {folder}")
    output = Path(__file__).resolve().parents[1] / 'environments.json'
    output.write_text('{\n' + ',\n'.join(f'  "{k}": {json.dumps(v)}' for k, v in presets.items()) + '\n}\n')
