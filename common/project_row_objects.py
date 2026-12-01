"""Intern large unchanged JSON fields without changing one byte on recovery."""
from collections import OrderedDict
from decimal import Decimal
import hashlib
import json

from common.backtest_storage import canonical,MARKER,MAX_RAW

THRESHOLD = 64*1024
ENCODING = 'project-row-parts-v1'
BATCH_ENCODING = 'project-change-batches-v1'
ENCODINGS = (ENCODING,BATCH_ENCODING)
BATCH_BYTES = 8*1024**2
MAX_BATCHES = 4096
MAX_BATCH_BYTES = 4*1024**3
DECODER = json.JSONDecoder(parse_float=Decimal,parse_int=Decimal)


def whitespace(raw,index):
    while index < len(raw) and raw[index].isspace():index+=1
    return index


def value_spans(raw):
    index = whitespace(raw,0)
    if index >= len(raw) or raw[index] != '{':
        raise ValueError('Captured row must be a JSON object')
    index = whitespace(raw,index+1)
    seen = set()
    while index < len(raw) and raw[index] != '}':
        name,index = DECODER.raw_decode(raw,index)
        if not isinstance(name,str) or name in seen:
            raise ValueError('Invalid captured column name')
        seen.add(name)
        index = whitespace(raw,index)
        if index >= len(raw) or raw[index] != ':':raise ValueError('Invalid captured row')
        start = whitespace(raw,index+1)
        _,index = DECODER.raw_decode(raw,start)
        yield start,index
        index = whitespace(raw,index)
        if index < len(raw) and raw[index] == ',':
            index = whitespace(raw,index+1)
            if index >= len(raw) or raw[index] == '}':raise ValueError('Invalid captured row')
        elif index >= len(raw) or raw[index] != '}':raise ValueError('Invalid captured row')
    if index >= len(raw) or whitespace(raw,index+1) != len(raw):
        raise ValueError('Invalid captured row end')


class RowObjects:
    def __init__(self,objects,*,batch_bytes=BATCH_BYTES):
        if type(batch_bytes) is not int or not 128<=batch_bytes<=32*1024**2:
            raise ValueError('Invalid change batch size')
        self.objects = objects
        self.batch_bytes = batch_bytes
        self.references = OrderedDict()
        self.values = OrderedDict()
        self.cached_bytes = 0

    def _intern(self,raw):
        value = dict(raw_json=raw)
        digest = hashlib.sha256(canonical(value)).hexdigest()
        if digest not in self.references:
            self.references[digest] = self.objects.write(value)
            if len(self.references)>2048:self.references.popitem(last=False)
        self.references.move_to_end(digest)
        return self.references[digest]

    def _value(self,reference):
        digest = reference[MARKER]['sha256']
        if digest in self.values:
            previous,raw,size = self.values[digest]
            if previous != reference:raise ValueError('Large value reference differs')
            self.values.move_to_end(digest)
            return raw
        value = self.objects.read(reference)
        if set(value) != {'raw_json'} or not isinstance(value['raw_json'],str):
            raise ValueError('Invalid large row value')
        raw = value['raw_json']
        _,end = DECODER.raw_decode(raw)
        if end != len(raw):raise ValueError('Invalid large JSON value')
        size = len(raw.encode())
        if size <= 16*1024*1024:
            while self.values and self.cached_bytes+size>16*1024*1024:
                _,(_,_,removed) = self.values.popitem(last=False)
                self.cached_bytes-=removed
            self.values[digest] = (reference,raw,size)
            self.cached_bytes+=size
        return raw

    def pack_row(self,raw):
        if raw is None or len(raw)<THRESHOLD:return raw
        parts,last = [],0
        for start,end in value_spans(raw):
            if len(raw[start:end].encode()) >= THRESHOLD:
                parts.extend((raw[last:start],self._intern(raw[start:end])))
                last = end
        if not parts:return raw
        parts.append(raw[last:])
        return {'_project_row_parts':parts}

    def unpack_row(self,value):
        if value is None or isinstance(value,str):return value
        if set(value) != {'_project_row_parts'}:raise ValueError('Unknown packed row')
        parts = value['_project_row_parts']
        if not isinstance(parts,list) or len(parts)<3 or len(parts)%2 != 1:
            raise ValueError('Invalid packed row parts')
        restored = []
        for index,part in enumerate(parts):
            if index%2 == 0:
                if not isinstance(part,str):raise ValueError('Invalid row literal part')
                restored.append(part)
            else:restored.append(self._value(part))
        raw = ''.join(restored)
        list(value_spans(raw))
        return raw

    def pack(self,payload):
        if set(payload) != {'changes','sequences'}:return payload
        changes,batches,size,total = [],[],32,0
        changed = False
        def flush():
            nonlocal changes,size,total
            reference=self.objects.write(dict(version=1,changes=changes))
            batches.append(reference)
            total+=reference[MARKER]['raw_bytes']
            if len(batches)>MAX_BATCHES or total>MAX_BATCH_BYTES:
                raise ValueError('Transaction change batches exceed bounded recovery budget')
            changes,size=[],32
        for row in payload['changes']:
            packed = dict(row)
            for field in ('old','new'):
                packed[field] = self.pack_row(row[field])
                changed |= isinstance(packed[field],dict)
            encoded_size=len(canonical(packed))+1
            if changes and size+encoded_size>self.batch_bytes:flush()
            changes.append(packed)
            size+=encoded_size
        if batches:
            if changes:flush()
            return dict(encoding=BATCH_ENCODING,batches=batches,
                        change_count=len(payload['changes']),sequences=payload['sequences'])
        return dict(changes=changes,sequences=payload['sequences'],encoding=ENCODING) if changed else payload

    def validate_payload(self,payload):
        encoding=payload.get('encoding')
        if encoding==BATCH_ENCODING:
            if set(payload)!={'encoding','batches','change_count','sequences'}:
                raise ValueError('Invalid transaction change batches')
            batches=payload['batches']
            if (not isinstance(batches,list) or not 1<=len(batches)<=MAX_BATCHES
                    or type(payload['change_count']) is not int or payload['change_count']<1):
                raise ValueError('Invalid transaction change batch counts')
            total=0
            for reference in batches:
                spec=reference[MARKER]
                if (set(reference)!={MARKER} or spec.get('version')!=1
                        or spec.get('bucket')!=self.objects.bucket
                        or spec.get('key')!=self.objects._key(spec.get('sha256'))
                        or type(spec.get('raw_bytes')) is not int or not 0<spec['raw_bytes']<=MAX_RAW):
                    raise ValueError('Invalid change batch reference')
                total+=spec['raw_bytes']
            if total>MAX_BATCH_BYTES:raise ValueError('Transaction change batches exceed bounded recovery budget')
        elif encoding==ENCODING:
            if set(payload)!={'changes','sequences','encoding'}:raise ValueError('Unknown transaction row encoding')
        elif encoding is not None or set(payload)!={'changes','sequences'}:
            raise ValueError('Unknown transaction payload')
        if not isinstance(payload['sequences'],list):raise ValueError('Invalid transaction sequences')
        if encoding!=BATCH_ENCODING and not isinstance(payload['changes'],list):
            raise ValueError('Invalid transaction changes')

    def iter_changes(self,payload):
        self.validate_payload(payload)
        encoding=payload.get('encoding')
        def records():
            if encoding!=BATCH_ENCODING:
                yield from payload['changes']
                return
            for reference in payload['batches']:
                value=self.objects.read(reference)
                if (set(value)!={'version','changes'} or value['version']!=1
                        or not isinstance(value['changes'],list) or not value['changes']):
                    raise ValueError('Invalid stored change batch')
                yield from value['changes']
        count=0
        for row in records():
            if encoding is None:
                count+=1
                yield row
                continue
            decoded = dict(row)
            for field in ('old','new'):decoded[field] = self.unpack_row(row[field])
            count+=1
            yield decoded
        if encoding==BATCH_ENCODING and count!=payload['change_count']:
            raise ValueError('Stored transaction change count differs')

    def unpack(self,payload):
        if 'encoding' not in payload:return payload
        return dict(changes=list(self.iter_changes(payload)),sequences=payload['sequences'])
