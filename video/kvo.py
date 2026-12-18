import json, soundfile as sf, numpy as np
from kokoro_onnx import Kokoro
k=Kokoro('kokoro/kokoro-v1.0.onnx','kokoro/voices-v1.0.bin')
for n,t in json.load(open('segs.json')):
    a,sr=k.create(t, voice='af_heart', speed=1.0, lang='en-us')
    sf.write(f'vo_{n}.wav', np.concatenate([a,np.zeros(int(sr*0.15))]), sr); print(n, round(len(a)/sr,1))
