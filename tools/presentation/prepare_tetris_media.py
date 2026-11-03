#!/usr/bin/env python3
"""Build a labeled, silent Tetris comparison from verified repository media."""
import argparse,hashlib,json,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
EXPECTED={'tetris-sampled.gif':'4498612a028fd97c2b078393a8de57ee90f8a97286ff8a36e53c5dec913ee0ed','tetris-webcam-vga.jpg':'923a37dd6fe28e5b3b8939a33e0d5c8f06a313269ba8ae67e847a99d1e9a11d9'}
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--assets',type=Path,required=True);p.add_argument('--font',default='/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf');a=p.parse_args()
 for name,sha in EXPECTED.items():
  if hashlib.sha256((a.assets/name).read_bytes()).hexdigest()!=sha:raise ValueError('Unexpected Tetris input: '+name)
 out=HERE/'public/tetris';out.mkdir(parents=True,exist_ok=True)
 filters="[0:v]scale=640:360,pad=640:720:0:180:color=0x101916,setsar=1[left];[1:v]scale=640:320:flags=neighbor,pad=640:720:0:200:color=0x101916,setsar=1[right];[left][right]hstack=inputs=2,drawtext=fontfile="+a.font+":text='Historical FPGA photograph':x=35:y=85:fontsize=26:fontcolor=white,drawtext=fontfile="+a.font+":text='Sampled emulator animation':x=675:y=85:fontsize=26:fontcolor=white,drawtext=fontfile="+a.font+":text='DE2-115 first run / PR 97':x=35:y=600:fontsize=22:fontcolor=white,drawtext=fontfile="+a.font+":text='3 simulation samples / not real-time':x=675:y=600:fontsize=22:fontcolor=white[v]"
 subprocess.run(['ffmpeg','-y','-v','error','-loop','1','-i',str(a.assets/'tetris-webcam-vga.jpg'),'-stream_loop','-1','-i',str(a.assets/'tetris-sampled.gif'),'-filter_complex',filters,'-map','[v]','-t','60','-r','30','-an','-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p','-movflags','+faststart',str(out/'project-demo.mp4')],check=True)
 (out/'provenance.local.json').write_text(json.dumps({'inputs':EXPECTED,'output_sha256':hashlib.sha256((out/'project-demo.mp4').read_bytes()).hexdigest(),'limitations':['Historical photo is not current build evidence.','GIF is sampled simulation, not physical or real-time footage.']},indent=2)+'\n')
if __name__=='__main__':main()
