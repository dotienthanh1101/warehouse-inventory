"""TAMPAR v1.0. Four test IDs across base, floor and table."""
from hashlib import sha256
import io
import json
import struct
import zipfile
import zlib
from parcel2d import ROOT

SOURCE = 'https://zenodo.org/records/10057090/files/tampar.zip'


def index():
    directory = bytearray((ROOT/'tampar_index.bin').read_bytes())
    if len(directory)!=351198 or directory[-98:-94]!=b'PK\x06\x06':
        raise ValueError('Wrong ZIP64 directory')
    # Rebase the directory and its locator in memory. Keep absolute member offsets.
    struct.pack_into('<Q',directory,len(directory)-34,351100)
    struct.pack_into('<Q',directory,len(directory)-50,0)
    with zipfile.ZipFile(io.BytesIO(directory)) as z:
        return {v.filename:v for v in z.infolist()}


def member(info,part):
    raw = (ROOT/f'tampar_{part}.bin').read_bytes()
    if info.compress_type!=8 or info.file_size>100_000_000 or raw[:4]!=b'PK\x03\x04':
        raise ValueError('Unexpected ZIP member')
    n,m = struct.unpack_from('<HH',raw,26)
    if raw[30:30+n].decode()!=info.filename:
        raise ValueError('Incorrect file')
    start = 30+n+m
    decoder = zlib.decompressobj(-15)
    data = decoder.decompress(raw[start:start+info.compress_size],info.file_size+1)
    if len(data)!=info.file_size or not decoder.eof or zlib.crc32(data)!=info.CRC:
        raise ValueError('Corrupt file')
    return data


def selection(files):
    for physical in range(10,14):
        for scene in ['floor','base','table']:
            prefix = f'tampar/test/{scene}/id_{physical}_'
            path = min(name for name in files if name.startswith(prefix) and name.endswith('.jpg'))
            yield str(physical),scene,path


def samples():
    files = index()
    coco = json.loads(member(files['tampar/tampar_test.json'],'labels'))
    seen = set()
    for i,(physical,scene,path) in enumerate(selection(files)):
        im, = [r for r in coco['images'] if 'tampar/'+r['file_name']==path]
        ann, = [r for r in coco['annotations'] if r['image_id']==im['id']]
        data = member(files[path],'img'+str(i))
        digest = sha256(data).hexdigest()
        if digest in seen or ann['iscrowd']:
            raise ValueError('Repeated or ambiguous image')
        seen.add(digest)
        yield physical,scene,im,ann,data
