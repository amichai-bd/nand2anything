#!/usr/bin/env python3
"""Decoded short-film audio/cue integrity and representative encoded-frame QA."""
import argparse,hashlib,json,subprocess,wave
from pathlib import Path
import numpy as np
from qa_render import correlation
from short_video import STORY,CUES,read,validate,HERE
from presentation import media_path

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('video',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 story=read(STORY);manifest=read(CUES);validate(story,manifest,True);a.output.mkdir(parents=True,exist_ok=True)
 probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(a.video)],text=True))
 duration=float(probe['format']['duration']);v=next(s for s in probe['streams'] if s['codec_type']=='video');au=next(s for s in probe['streams'] if s['codec_type']=='audio')
 if abs(duration-story['durationSeconds'])>.15 or v['codec_name']!='h264' or au['codec_name']!='aac':raise ValueError('Wrong short-film duration or codecs')
 raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(a.video),'-vn','-ac','1','-ar','24000','-f','f32le','-']);decoded=np.frombuffer(raw,dtype='<f4');rows=[]
 by_number={item['number']:item for item in manifest['scenes']}
 for scene in story['scenes']:
  item=by_number[scene['number']]
  with wave.open(str(media_path(HERE/'public',item['path'])),'rb') as w:expected=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').astype(np.float32)/32768
  begin=round(scene['startSeconds']*24000);choices=[]
  for shift in range(-2,3):
   start=begin+shift;actual=decoded[start:start+len(expected)]
   if start>=0 and len(actual)==len(expected):choices.append((correlation(expected,actual),shift,actual))
  score,shift,actual=max(choices,key=lambda x:x[0]);ratio=float(np.linalg.norm(actual)/np.linalg.norm(expected))
  if score<.97 or not .8<ratio<1.2:raise ValueError('Missing, shifted or changed short narration')
  cues=[]
  for c in item['cues']:
   lo=c['start_sample'];hi=c['end_sample'];r=correlation(expected[lo:hi],actual[lo:hi]);
   if r<.97:raise ValueError('Short sentence cue audio mismatch')
   cues.append({'id':c['id'],'correlation':r})
  rows.append({'scene':scene['number'],'correlation':score,'alignment_shift_samples':shift,'cues':cues})
  for label,t in [('start',scene['startSeconds']),('middle',scene['startSeconds']+scene['durationSeconds']/2),('end',scene['startSeconds']+scene['durationSeconds']-.1)]:
   subprocess.run(['ffmpeg','-v','error','-y','-ss',str(t),'-i',str(a.video),'-frames:v','1','-q:v','2',str(a.output/f'scene-{scene["number"]:02d}-{label}.jpg')],check=True)
 report={'filename':a.video.name,'sha256':hashlib.sha256(a.video.read_bytes()).hexdigest(),'bytes':a.video.stat().st_size,'duration_seconds':duration,'width':v['width'],'height':v['height'],'voice':manifest['voice'],'speed':manifest['speed'],'scenes':rows,'limitations':'Signal integrity and extracted frames, not subjective listening approval.'};(a.output/'qa.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'duration':duration,'scenes':len(rows),'cues':sum(len(x['cues']) for x in rows),'minimum_correlation':min(x['correlation'] for x in rows)}))
if __name__=='__main__':main()
