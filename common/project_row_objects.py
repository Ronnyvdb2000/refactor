"""Intern large unchanged JSON fields without changing one byte on recovery."""
from collections import OrderedDict
from decimal import Decimal
import hashlib
import json

from common.backtest_storage import canonical,MARKER

THRESHOLD = 64*1024
ENCODING = 'project-row-parts-v1'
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
    def __init__(self,objects):
        self.objects = objects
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
        changes = []
        changed = False
        for row in payload['changes']:
            packed = dict(row)
            for field in ('old','new'):
                packed[field] = self.pack_row(row[field])
                changed |= isinstance(packed[field],dict)
            changes.append(packed)
        return dict(changes=changes,sequences=payload['sequences'],encoding=ENCODING) if changed else payload

    def unpack(self,payload):
        if 'encoding' not in payload:return payload
        if payload['encoding'] != ENCODING or set(payload) != {'changes','sequences','encoding'}:
            raise ValueError('Unknown transaction row encoding')
        changes = []
        for row in payload['changes']:
            decoded = dict(row)
            for field in ('old','new'):decoded[field] = self.unpack_row(row[field])
            changes.append(decoded)
        return dict(changes=changes,sequences=payload['sequences'])
