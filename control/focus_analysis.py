"""Focus metrics from isolated stars in linear RAW green pixels."""
import numpy as np
import rawpy,sep,astroalign
from scipy.spatial import cKDTree


def inspect_raw(path):
    with rawpy.imread(str(path)) as raw:
        rgb=raw.postprocess(half_size=True,no_auto_bright=True,adjust_maximum_thr=0,
            gamma=(1,1),output_bps=16,use_camera_wb=True)
    gray=np.ascontiguousarray(rgb[:,:,1],dtype=np.float32)/65535
    bg=sep.Background(gray,bw=64,bh=64,fw=3,fh=3)
    data=np.ascontiguousarray(gray-bg.back())
    stars=sep.extract(data,6,err=bg.rms(),minarea=8)
    h,w=gray.shape
    good=(stars['flag']==0)&(stars['b']>.7)&(stars['a']<18)&(stars['a']/stars['b']<3)
    good&=(stars['x']>.12*w)&(stars['x']<.88*w)&(stars['y']>.12*h)&(stars['y']<.88*h)
    stars=stars[good];stars=stars[np.argsort(stars['flux'])[::-1]][:180]
    points=np.column_stack((stars['x'],stars['y']))
    if len(points)<8:return {'points':np.empty((0,2)),'hfr':np.empty(0),'flux':np.empty(0)}
    isolated=cKDTree(points).query(points,k=2)[0][:,1]>32
    flux,error,flags=sep.sum_circle(data,stars['x'],stars['y'],14,err=bg.globalrms,subpix=5)
    radius,rflags=sep.flux_radius(data,stars['x'],stars['y'],np.full(len(stars),14.),.5,normflux=flux,subpix=5)
    peaks=np.array([gray[round(y)-4:round(y)+5,round(x)-4:round(x)+5].max() for x,y in points])
    good=isolated&(flags==0)&(rflags==0)&np.isfinite(radius)&(radius>.6)&(radius<10)&(peaks<.85)&(flux/error>3)
    return {'points':points[good]*2+.5,'hfr':radius[good]*2,'flux':flux[good]}


def summarize(samples):
    eligible=[s for s in samples if len(s['catalog']['hfr'])>=8]
    reference=min(eligible,key=lambda s:float(np.median(s['catalog']['hfr']))) if eligible else None
    measured=[];pairings=[]
    for sample in samples:
        pair=None
        cat=sample['catalog'];row={'focus':sample['focus'],'file':str(sample['path']),
            'stars':len(cat['hfr']),'hfr_px':float(np.median(cat['hfr'])) if len(cat['hfr']) else None,
            'paired_ratio':None,'matched_stars':0,'status':'For få stjerner / uskarpt eller skyer'}
        if any(sample is candidate for candidate in eligible):
            if sample is reference:
                pair=(np.arange(len(cat['hfr'])),np.arange(len(cat['hfr'])))
                row.update(paired_ratio=1.,matched_stars=len(cat['hfr']),status='Målt')
            else:
                try:
                    ref=reference['catalog']
                    transform,pairs=astroalign.find_transform(cat['points'],ref['points'],max_control_points=70)
                    if len(pairs[0])<5:raise ValueError('For få geometriske matches')
                    dist,idx=cKDTree(ref['points']).query(transform(cat['points']),distance_upper_bound=4)
                    valid=np.isfinite(dist);si=np.flatnonzero(valid);ri=idx[valid]
                    # Keep one source per reference star.
                    unique={}
                    for a,b in sorted(zip(si,ri),key=lambda pair:dist[pair[0]]):unique.setdefault(int(b),int(a))
                    ri=np.array(list(unique),int);si=np.array(list(unique.values()),int)
                    if len(si)<8:raise ValueError('For få fælles stjerner')
                    flux_ratio=float(np.median(cat['flux'][si]/ref['flux'][ri]))
                    if not .5<flux_ratio<2:raise ValueError('Lysstyrken ændrede sig for meget; mulige skyer')
                    pair=(si,ri)
                    row.update(paired_ratio=float(np.median(cat['hfr'][si]/ref['hfr'][ri])),
                        matched_stars=len(si),hfr_px=float(np.median(cat['hfr'][si])),status='Målt')
                except Exception as exc:row['status']='Kan ikke sammenlignes: '+str(exc)[:110]
        measured.append(row);pairings.append(pair)
    comparable_pairs=[pair for pair in pairings if pair is not None]
    common=sorted(set.intersection(*(set(map(int,pair[1])) for pair in comparable_pairs))) if comparable_pairs else []
    if len(common)>=8:
        for sample,row,pair in zip(samples,measured,pairings):
            if pair is None:continue
            lookup={int(ref):int(src) for src,ref in zip(*pair)}
            source_indices=[lookup[i] for i in common]
            values=sample['catalog']['hfr'][source_indices]
            row.update(hfr_px=float(np.median(values)),matched_stars=len(common),
                paired_ratio=float(np.median(values/reference['catalog']['hfr'][common])))
    rows=[]
    for value in dict.fromkeys(s['focus'] for s in samples):
        group=[r for r in measured if r['focus']==value];valid=[r for r in group if r['paired_ratio'] is not None]
        rows.append({'focus':value,'frames':len(group),'stars':max(r['stars'] for r in group),
            'matched_stars':min((r['matched_stars'] for r in valid),default=0),
            'hfr_px':float(np.median([r['hfr_px'] for r in valid])) if valid else None,
            'paired_ratio':float(np.median([r['paired_ratio'] for r in valid])) if valid else None,
            'status':'Målt' if valid else group[-1]['status']})
    comparable=[r for r in rows if r['paired_ratio'] is not None]
    best=min(comparable,key=lambda r:r['paired_ratio'])['focus'] if len(comparable)>=2 else None
    return {'rows':rows,'frames':measured,'best_focus':best,
        'message':f'Bedst målt: fokus {best:.1f}' if best is not None else 'For få sammenlignelige indstillinger til at vælge bedste fokus',
        'method':'Halvlysradius (HFR) i lineær RAW-grønkanal. Registrerede, fælles stjerner bruges til rangering. Mindre er skarpere. Telefonens fokusværdi har én decimal.'}
