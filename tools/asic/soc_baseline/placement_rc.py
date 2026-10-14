"""Finite native placement-PI evidence parser, proposed for the distinct CTS stage."""
import math
import hashlib,json

def verify(text, estimated):
    lines=[line.split('\t') for line in text.splitlines()]
    if lines[:2] != [['schema','n2a-native-placement-pi/1'],['estimated',str(int(estimated))]]:
        raise ValueError('Wrong estimator state or native RC schema')
    nets={}; drivers={}; odb=set(); pins=set()
    for row in lines[2:]:
        if row[0]=='net' and len(row)==6:
            _,name,db,*counts=row
            if name in nets or db in odb or not name or not db:raise ValueError('Duplicate/empty net identity')
            if any(not n.isdigit() or str(int(n))!=n for n in counts):raise ValueError('Malformed RC net counts')
            nets[name]=(db,*map(int,counts));odb.add(db);drivers[name]=[]
        elif row[0]=='driver' and len(row)==7:
            _,name,pin,*pis=row
            if name not in nets or not pin or pin in pins:raise ValueError('Wrong/duplicate driver identity')
            values=[]
            for pi in pis:
                if pi=='none':values.append(None);continue
                try:v=tuple(map(float,pi.split(',')))
                except ValueError as exc:raise ValueError('Malformed native PI value') from exc
                if len(v)!=3 or not all(math.isfinite(x) and x>=0 for x in v):raise ValueError('Invalid native PI tuple')
                values.append(v)
            drivers[name].append((pin,values));pins.add(pin)
        else:raise ValueError('Malformed/unknown native RC row')
    if not nets or not pins:raise ValueError('Missing RC net/driver inventory')
    eligible=0;present=0
    for name,(_,it,bt,count) in nets.items():
        rows=drivers[name]
        if count!=len(rows):raise ValueError('Native RC driver coverage differs')
        for pin,pis in rows:
            present+=sum(pi is not None for pi in pis)
            if not estimated and any(pi is not None for pi in pis):raise ValueError('Retained native RC before estimation')
        if it+bt>=2:
            if count!=1:raise ValueError('Connected signal net is not singly driven')
            eligible+=1
            if estimated and any(pi is None for pi in rows[0][1]):raise ValueError('Connected driver lacks complete rise/fall min/max placement RC: '+name)
    if not eligible:raise ValueError('No connected placement-RC driver coverage')
    inventory={'nets':nets,'drivers':{n:[p for p,_ in rows] for n,rows in drivers.items()}}
    identity=hashlib.sha256(json.dumps(inventory,sort_keys=True).encode()).hexdigest()
    return {'inventory_sha256':identity,'nets':len(nets),'drivers':len(pins),'eligible_connected_drivers':eligible,'pi_tuples':present,'estimated':estimated}


def without_propagation(text, clocks):
    """Remove exactly the native writer's four propagation commands, no normalization."""
    expected={f'set_propagated_clock [get_clocks {{{clock}}}]\n' for clock in clocks}
    rows=text.splitlines(keepends=True)
    if any(rows.count(line)!=1 for line in expected):raise ValueError('Missing/duplicate exact clock propagation')
    if any(line.lstrip().startswith('set_propagated_clock') and line not in expected for line in rows):
        raise ValueError('Unknown clock propagation command')
    return ''.join(line for line in rows if line not in expected)


def pair(before, after, driver_count):
    first=verify(before,False);last=verify(after,True)
    if first['inventory_sha256']!=last['inventory_sha256']:raise ValueError('RC observation changed signal inventory')
    if first['drivers']!=driver_count:raise ValueError('RC driver coverage differs from physical facts')
    return {'before':first,'after':last,'model':'native_placement_pi','routed_or_extracted':False}
