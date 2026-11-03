"""Local neural TTS with measured sentence cues and optional fixed footage slots."""
import argparse, hashlib, json, os, pathlib, re, subprocess, tempfile
# Must precede ONNX initialization; post-import API suppression is too late.
# https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
import numpy as np
import soundfile as sf
import onnxruntime as ort
ort.disable_telemetry_events()
from kokoro_onnx import Kokoro
from inference_contract import verify_models

PRONUNCIATIONS = {'nand2anything':'NAND to anything','nand2tetris':'NAND to Tetris','nand2mario':'NAND to Mario','nand2doom':'NAND to Doom','nand2linux':'NAND to Linux','FPGA':'F P G A','RTL':'R T L','DV':'D V','QA':'Q A','CI':'C I','IPC':'I P C','TLBs':'T L Bs','TLB':'T L B','SDRAM':'S D RAM','MMU':'M M U','CSRs':'C S Rs','CSR':'C S R','UART':'you art','PS/2':'P S two','JTAG':'J tag','RISC-V':'risk five','RV32IMA':'R V thirty two I M A','RV32IM':'R V thirty two I M','GitHub':'Git hub','PMON':'P mon','Sv32':'S V thirty two','DMA':'D M A','VGA':'V G A','OpenSBI':'Open S B I','LR35902':'L R thirty five nine oh two','OAM':'O A M','ASCII':'as key','DoomGeneric':'Doom Generic'}
def spoken_text(text):
    for source,target in sorted(PRONUNCIATIONS.items(),key=lambda x:-len(x[0])):
        text=re.sub(r'(?<!\w)'+re.escape(source)+r'(?!\w)',target,text,flags=re.I)
    return text

def split_sentences(text):
    # Never infer cue times from word counts. Each returned text is synthesized independently.
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+',text.strip()) if s.strip()]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--story',type=pathlib.Path,default=pathlib.Path('data/story.json'))
    p.add_argument('--models',type=pathlib.Path,required=True)
    p.add_argument('--output',type=pathlib.Path,default=pathlib.Path('public/voice-synced'))
    p.add_argument('--manifest',type=pathlib.Path,default=pathlib.Path('narration-cues.local.json'))
    p.add_argument('--voice',default='af_heart');p.add_argument('--speed',type=float,default=.98)
    p.add_argument('--scenes',nargs='*',type=int);p.add_argument('--pause',type=float,default=.22)
    p.add_argument('--normalize',action='store_true')
    p.add_argument('--clause-map',type=pathlib.Path,help='Optional exact sentence-to-clause arrays; joined text must match.')
    a=p.parse_args()
    clause_map=json.loads(a.clause_map.read_text()) if a.clause_map else {}
    for sentence,clauses in clause_map.items():
        if ' '.join(clauses)!=sentence or not clauses:raise ValueError('Clause map must preserve exact canonical text')
    public=(pathlib.Path(__file__).resolve().parent/'public').resolve()
    a.output=a.output.resolve()
    if not a.output.is_relative_to(public):raise ValueError('Narrator output must be beneath this package public directory')
    a.output.mkdir(parents=True,exist_ok=True)
    story=json.loads(a.story.read_text());model,voices=verify_models(a.models)
    manifest={'engine':'kokoro-onnx','engine_version':'0.6.1','voice':a.voice,'speed':a.speed,'sample_rate':24000,'cue_method':'Exact sample boundaries from independent sentence synthesis; not word-level forced alignment.','source_sha256':hashlib.sha256(a.story.read_bytes()).hexdigest(),'model_sha256':hashlib.sha256(model.read_bytes()).hexdigest(),'voices_sha256':hashlib.sha256(voices.read_bytes()).hexdigest(),'scenes':[]}
    print('Loading model',flush=True);k=Kokoro(str(model),str(voices));print('Loaded',flush=True)
    sr=24000
    for scene in story['scenes']:
        n=scene['number']
        if a.scenes and n not in a.scenes:continue
        explicit=scene.get('narrationSegments')
        segments=explicit or [{'offsetSeconds':0,'text':scene['narration']}]
        if explicit:
            previous_end=0
            for segment in segments:
                if segment['offsetSeconds'] < previous_end or segment['durationSeconds'] <= 0:
                    raise ValueError('Narration segments overlap, are out of order, or have invalid duration')
                previous_end=segment['offsetSeconds']+segment['durationSeconds']
            if ' '.join(s['text'].strip() for s in segments) != scene['narration'].strip():
                raise ValueError('Segment text differs from canonical narration')
        audio=np.zeros(round(scene['durationSeconds']*sr),dtype=np.float32) if explicit else np.zeros(0,dtype=np.float32)
        cues=[];segment_records=[]
        for segment_index,segment in enumerate(segments):
            pieces=[np.zeros(round(.25*sr),dtype=np.float32)];cursor=len(pieces[0]);local_cues=[]
            sentences=[]
            for parent_index,sentence in enumerate(split_sentences(segment['text'])):
                clauses=clause_map.get(sentence,[sentence])
                for clause_index,text in enumerate(clauses):sentences.append((parent_index,clause_index,len(clauses),text))
            for sentence_index,(parent_index,clause_index,clause_count,text) in enumerate(sentences):
                spoken=spoken_text(text);samples,rate=k.create(spoken,voice=a.voice,speed=a.speed,lang='en-us',trim=True)
                assert rate==sr
                offset=round(segment['offsetSeconds']*sr)
                cue={'id':(f'scene-{n:02d}-segment-{segment_index+1:02d}-sentence-{sentence_index+1:02d}' if explicit else f'scene-{n:02d}-sentence-{sentence_index+1:02d}'),'segment_index':segment_index,'parent_sentence_index':parent_index,'clause_index':clause_index,'clause_count':clause_count,'text':text,'tts_text':spoken,'start_sample':offset+cursor,'end_sample':offset+cursor+len(samples),'start_seconds':round((offset+cursor)/sr,6),'end_seconds':round((offset+cursor+len(samples))/sr,6)}
                parent_id=f'scene-{n:02d}-'+(f'segment-{segment_index+1:02d}-' if explicit else '')+f'sentence-{parent_index+1:02d}'
                cue['parent_sentence_id']=parent_id
                cue['id']=parent_id+(f'-clause-{clause_index+1:02d}' if clause_count>1 else '')
                local_cues.append(cue);pieces.append(samples);cursor+=len(samples)
                if sentence_index<len(sentences)-1:
                    gap=np.zeros(round(a.pause*sr),dtype=np.float32);pieces.append(gap);cursor+=len(gap)
            pieces.append(np.zeros(round(.35*sr),dtype=np.float32));block=np.concatenate(pieces)
            if explicit:
                slot=round(segment['durationSeconds']*sr)
                if len(block)>slot:
                    raise RuntimeError(f'Scene {n} segment {segment_index+1} speech {len(block)/sr:.3f}s exceeds slot {slot/sr:.3f}s; revise text or timing, never truncate.')
                start=round(segment['offsetSeconds']*sr)
                if start+slot>len(audio):raise ValueError('Segment exceeds scene duration')
                audio[start:start+len(block)]=block
            else:audio=block
            cues.extend(local_cues);segment_records.append({'offset_seconds':segment['offsetSeconds'],'speech_duration_seconds':round(len(block)/sr,6),'slot_seconds':segment.get('durationSeconds')})
        peak=float(abs(audio).max());audio*=min(1,.95/peak)
        path=a.output/f'scene-{n:02d}.wav';sf.write(path,audio,sr,subtype='PCM_16')
        loudness=None
        if a.normalize:
            temp=path.with_suffix('.normalizing.wav')
            result=subprocess.run(['ffmpeg','-hide_banner','-nostdin','-y','-i',str(path),'-af','loudnorm=I=-18:TP=-1.5:LRA=7:print_format=json','-ar',str(sr),'-ac','1',str(temp)],check=True,capture_output=True,text=True)
            match=re.search(r'\{\s*"input_i".*?\}',result.stderr,re.S);loudness=json.loads(match.group()) if match else None
            normalized,nsr=sf.read(temp)
            if nsr!=sr or len(normalized)!=len(audio):raise RuntimeError('Normalization changed timing')
            temp.replace(path)
        final,rate=sf.read(path)
        if not np.isfinite(final).all() or (abs(final)>=.999).any():raise RuntimeError('Invalid or clipped output')
        record={'number':n,'path':path.relative_to(public).as_posix(),'duration_seconds':round(len(final)/sr,6),'target_seconds':scene['durationSeconds'],'recommended_min_scene_seconds':int(np.ceil(len(final)/sr+1.5)) if not explicit else scene['durationSeconds'],'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'peak':float(abs(final).max()),'clipped_samples':0,'segments':segment_records,'cues':cues,'loudness':loudness}
        if explicit:
            record['segment_cues']=[{'id':f'scene-{n:02d}-segment-{i+1:02d}','start_seconds':seg['offsetSeconds'],'end_seconds':seg['offsetSeconds']+seg['durationSeconds'],'text':seg['text']} for i,seg in enumerate(segments)]
        manifest['scenes'].append(record);a.manifest.write_text(json.dumps(manifest,indent=2))
        print(f'DONE scene{n} audio={record["duration_seconds"]} target={record["target_seconds"]} cues={len(cues)}',flush=True)
    print('ALL COMPLETE',flush=True)
if __name__=='__main__':main()
