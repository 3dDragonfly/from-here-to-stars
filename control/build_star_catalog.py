"""Rebuild from a checksum-pinned local HYG 4.1 CSV. No download is performed."""
import argparse,csv,hashlib,json,math,sqlite3
from pathlib import Path
from star_catalog import normalize
SOURCE_SHA256='d9f69fd86bbf90a4e4d52b4c5c53eacfa6dfc0bfdef85bfd94f095e0bebe4ebd'
SOURCE_COMMIT='c7f7f883fe678cc7680169a50ccd7dcc49b060ce'
SOURCE_URL='https://raw.githubusercontent.com/astronexus/HYG-Database/'+SOURCE_COMMIT+'/hyg/CURRENT/hygdata_v41.csv'

def number(value):return float(value) if value else None

def build(source,output):
    with source.open('rb') as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
    if checksum!=SOURCE_SHA256:raise ValueError('HYG source checksum mismatch; expected the documented v4.1 source')
    output.parent.mkdir(parents=True,exist_ok=True);temporary=output.with_suffix('.building')
    if temporary.exists():temporary.unlink()
    db=sqlite3.connect(temporary)
    try:
        db.execute('PRAGMA journal_mode=OFF');db.execute('PRAGMA temp_store=MEMORY')
        db.execute('CREATE TABLE metadata (key TEXT PRIMARY KEY,value TEXT NOT NULL) WITHOUT ROWID')
        db.execute("""CREATE TABLE objects (
            id TEXT PRIMARY KEY,name TEXT NOT NULL,label TEXT NOT NULL,
            ra_deg REAL NOT NULL CHECK(ra_deg>=0 AND ra_deg<360),
            dec_deg REAL NOT NULL CHECK(dec_deg>=-90 AND dec_deg<=90),
            magnitude REAL,constellation TEXT NOT NULL,spectral_type TEXT,
            pm_ra_masyr REAL,pm_dec_masyr REAL,normalized_name TEXT NOT NULL,search_terms TEXT NOT NULL
        ) WITHOUT ROWID""")
        count=0
        with source.open(newline='',encoding='utf-8-sig') as stream:
            for row in csv.DictReader(stream):
                if row['id']=='0':continue
                ra=float(row['ra'])*15;dec=float(row['dec'])
                if not math.isfinite(ra) or not math.isfinite(dec) or not 0<=ra<360 or not -90<=dec<=90:raise ValueError('Invalid coordinates in source')
                ids=[prefix+' '+row[key] for prefix,key in [('HIP','hip'),('HD','hd'),('HR','hr')] if row[key]]
                if row['gl']:ids.append(row['gl'])
                ids.append('HYG '+row['id'])
                name=row['proper'] or row['bf'].strip() or ids[0]
                label=name+' · '+ids[0] if name!=ids[0] else name
                aliases=[name,*ids,row['bf'],row['var'],row['con']]
                if row['bayer']:aliases.append(row['bayer']+' '+row['con'])
                if row['flam']:aliases.append(row['flam']+' '+row['con'])
                if row['proper']=='Polaris':aliases.extend(('Nordstjernen','North Star'))
                if row['proper'].startswith('Barnard'):aliases.append('Barnards Star')
                normalized=[normalize(s) for s in aliases if s]
                terms=' | '.join(normalized+[s.replace(' ','') for s in normalized])
                db.execute('INSERT INTO objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                    ('hyg:'+row['id'],name,label,ra,dec,number(row['mag']),row['con'],row['spect'],number(row['pmra']),number(row['pmdec']),normalize(name),terms))
                count+=1
        db.execute('INSERT INTO objects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
            ('m31','Andromeda / M31','Andromeda / M31',10.68458,41.26917,None,'And','',None,None,'andromeda m31','andromeda m31 m 31 ngc 224 ngc224 andromedagalaksen'))
        db.execute('CREATE INDEX constellation_magnitude ON objects(constellation,magnitude)')
        info={'schema_version':'1','source':'HYG 4.1 / David Nash, Astronexus','source_url':SOURCE_URL,
            'source_sha256':checksum,'license':'CC BY-SA 4.0','license_url':'https://creativecommons.org/licenses/by-sa/4.0/',
            'epoch':'J2000.0','star_count':str(count),'object_count':str(count+1),'extra_objects':'M31: pre-existing Astropy/SIMBAD coarse target'}
        db.executemany('INSERT INTO metadata VALUES (?,?)',info.items());db.commit()
        if count<110000:raise ValueError('Unexpectedly incomplete HYG catalogue')
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Invalid database')
    finally:db.close()
    temporary.replace(output)
    manifest={**info,'database_sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'database_bytes':output.stat().st_size}
    output.with_suffix('.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(manifest,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('source',type=Path)
    parser.add_argument('--output',type=Path,default=Path(__file__).resolve().parent/'assets/star_catalog.sqlite3')
    args=parser.parse_args();build(args.source,args.output)
