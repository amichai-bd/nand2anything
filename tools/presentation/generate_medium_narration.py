#!/usr/bin/env python3
"""Generate medium speech locally, applying and recording per-scene speed overrides."""
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--models',type=Path,required=True);p.add_argument('--story',type=Path,default=HERE/'data/medium-story.json');p.add_argument('--output',type=Path,default=HERE/'public/voice-medium');p.add_argument('--manifest',type=Path,default=HERE/'medium-narration.local.json');a=p.parse_args()
 output=a.output.resolve();allowed=(HERE/'public/voice-medium').resolve()
 if not output.is_relative_to(allowed):raise ValueError('Medium output must remain under public/voice-medium')
 protected={p.resolve() for p in [HERE/'data/story.json',HERE/'data/short-story.json',HERE/'data/narration-cues.json',HERE/'data/short-narration.json',HERE/'data/medium-narration.json']}
 if a.story.resolve() in protected or a.manifest.resolve() in protected or a.manifest.resolve()==a.story.resolve():raise ValueError('Medium generation cannot overwrite or consume protected canonical inputs')
 if not a.manifest.name.endswith('.local.json'):raise ValueError('Generation manifest must use a .local.json filename')
 a.output=output
 source=hashlib.sha256(a.story.read_bytes()).hexdigest();story=json.loads(a.story.read_text());voice=story['voice'];groups={}
 for scene in story['scenes']:
  speed=voice.get('sceneSpeeds',{}).get(str(scene['number']),voice['speed']);groups.setdefault(speed,[]).append(scene['number'])
 merged=None
 for index,(speed,numbers) in enumerate(groups.items()):
  partial=a.manifest.with_name(a.manifest.stem+f'.part-{index}.local.json')
  subprocess.run([sys.executable,str(HERE/'generate_narration.py'),'--story',str(a.story),'--models',str(a.models),'--output',str(a.output),'--manifest',str(partial),'--voice',voice['id'],'--speed',str(speed),'--pause',str(voice['pauseSeconds']),'--normalize','--scenes',*[str(n) for n in numbers]],check=True)
  result=json.loads(partial.read_text())
  if result['source_sha256']!=source or hashlib.sha256(a.story.read_bytes()).hexdigest()!=source:raise ValueError('Story changed during synthesis')
  if merged is None:merged={**result,'speed':voice['speed'],'scenes':[]}
  for item in result['scenes']:
   item.update(speed=speed,voice=voice['id'],source_sha256_at_synthesis=source);merged['scenes'].append(item)
 merged['scenes'].sort(key=lambda s:s['number']);a.manifest.write_text(json.dumps(merged,indent=2)+'\n')
 print('Generated complete medium narration with explicit scene speeds.')
if __name__=='__main__':main()
