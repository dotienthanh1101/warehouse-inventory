"""Read selected members of Parcel2D Real v1 via the official ZIP directory."""
from hashlib import sha256
from pathlib import Path
import json
import struct
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[3]/'docs/test_reports'
SOURCE = 'https://zenodo.org/records/8031971/files/parcel2d_real.zip'
RANGES = dict(index=(2276073398,2276616913),frames=(0,39574033),extra=(39574034,59165431),
              labels=(320549740,320728003),case49=(97685879,98779124),
              case59=(121385237,122515764),case90=(199955896,201093217),
              case92=(203310729,204397993),case129=(282215989,283339121))


def part(name):
    path = ROOT/f'parcel2d_{name}.bin'
    start,end = RANGES[name]
    if path.stat().st_size!=end-start+1:
        raise ValueError('Incomplete '+name)
    return path


def read(stream,info,offset):
    if info.compress_type!=8 or info.file_size>16_000_000:
        raise ValueError('Unexpected compression or size')
    stream.seek(info.header_offset+RANGES['index'][0]-offset)
    header = stream.read(30)
    n,m = struct.unpack_from('<HH',header,26)
    if header[:4]!=b'PK\x03\x04' or stream.read(n).decode()!=info.filename:
        raise ValueError('Wrong member')
    stream.read(m)
    decoder = zlib.decompressobj(-15)
    raw = decoder.decompress(stream.read(info.compress_size),info.file_size+1)
    if not decoder.eof or len(raw)!=info.file_size or zlib.crc32(raw)!=info.CRC:
        raise ValueError('Archive corruption')
    return raw


def samples():
    with zipfile.ZipFile(part('index')) as z,part('labels').open('rb') as f:
        coco = json.loads(read(f,z.getinfo('parcel2d_real/parcel2d_real_validation.json'),RANGES['labels'][0]))
        by_path = {'parcel2d_real/'+im['file_name']:im for im in coco['images']}
        photos = [v for v in z.infolist() if v.filename in by_path][:16]
    known = set()
    with part('frames').open('rb') as stream,part('extra').open('rb') as more:
        for photo in photos:
            offset = RANGES['extra'][0]
            raw = (read(stream,photo,0) if photo.header_offset+RANGES['index'][0]<offset
                   else read(more,photo,offset))
            digest = sha256(raw).hexdigest()
            if digest in known:
                raise ValueError('Duplicate image')
            known.add(digest)
            image = by_path[photo.filename]
            annotations = [r for r in coco['annotations'] if r['image_id']==image['id']]
            yield image,raw,annotations
    if len(known)!=16:
        raise ValueError('Incomplete sample')
    # All remaining validation images with another polygon covering >=1% of a box.
    with zipfile.ZipFile(part('index')) as z:
        for path,image in by_path.items():
            key = 'case'+str(image['id'])
            if key not in RANGES:
                continue
            with part(key).open('rb') as f:
                raw = read(f,z.getinfo(path),RANGES[key][0])
            known.add(sha256(raw).hexdigest())
            yield image,raw,[r for r in coco['annotations'] if r['image_id']==image['id']]
    if len(known)!=21:
        raise ValueError('Incomplete or repeated stress image')
