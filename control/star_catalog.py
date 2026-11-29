"""Read-only bundled HYG catalogue. No network, downloads or runtime database writes."""
import math,re,sqlite3,unicodedata
from contextlib import closing
from pathlib import Path

CATALOG_PATH=Path(__file__).resolve().parent/'assets/star_catalog.sqlite3'

def normalize(value):
    text=unicodedata.normalize('NFKD',str(value).casefold())
    return ' '.join(re.findall(r'[a-z0-9]+',''.join(c for c in text if not unicodedata.combining(c))))

class StarCatalog:
    def __init__(self,path=CATALOG_PATH):
        self.path=Path(path).resolve()
        if not self.path.is_file():raise RuntimeError('Det lokale stjernekatalog mangler. Hent hele app-mappen igen.')
        with closing(self.connect()) as db:
            self.info=dict(db.execute('SELECT key,value FROM metadata'))
            if self.info.get('schema_version')!='1':raise RuntimeError('Ukendt stjernekatalogversion')
            self.constellations=tuple(r[0] for r in db.execute("SELECT DISTINCT constellation FROM objects WHERE constellation<>'' ORDER BY constellation"))
    def connect(self):
        db=sqlite3.connect(self.path.as_uri()+'?mode=ro&immutable=1',uri=True)
        db.row_factory=sqlite3.Row
        return db
    def get(self,object_id):
        with closing(self.connect()) as db:
            row=db.execute('SELECT * FROM objects WHERE id=?',(object_id,)).fetchone()
            return dict(row) if row else None
    def search(self,query='',constellation='',max_magnitude=None,limit=100):
        if not 1<=limit<=500:raise ValueError('Resultatgrænsen skal være 1–500')
        if len(query)>120:raise ValueError('Søgeteksten er for lang')
        query=normalize(query);where=[];args=[]
        identifier=re.fullmatch(r'(hip|hd|hr|hyg|gl|gj)\s*(\d+(?:\s+\d+)?[a-z]?)',query)
        if identifier:
            where.append("(instr(' | '||search_terms||' | ',?)>0 OR instr(' | '||search_terms||' | ',?)>0)")
            args.extend((' | '+identifier[1]+' '+identifier[2]+' | ',' | '+identifier[1]+identifier[2].replace(' ','')+' | '))
        elif query:
            where.append('(search_terms LIKE ? OR search_terms LIKE ?)')
            args.extend(('%'+query+'%','%'+query.replace(' ','')+'%'))
        if constellation:
            if constellation not in self.constellations:raise ValueError('Ukendt stjernebillede')
            where.append('constellation=?');args.append(constellation)
        if max_magnitude is not None:
            magnitude=float(max_magnitude)
            if not math.isfinite(magnitude) or not -30<=magnitude<=30:raise ValueError('Kontrollér størrelsesklassen')
            where.append('magnitude<=?');args.append(magnitude)
        sql='SELECT * FROM objects'+(' WHERE '+' AND '.join(where) if where else '')
        sql+=' ORDER BY CASE WHEN normalized_name=? THEN 0 WHEN normalized_name LIKE ? THEN 1 ELSE 2 END, magnitude IS NULL, magnitude, label, id LIMIT ?'
        args.extend((query,query+'%',limit))
        with closing(self.connect()) as db:return [dict(row) for row in db.execute(sql,args)]
