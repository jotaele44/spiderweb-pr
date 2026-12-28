"""Manual public admin replay; needs prepared isolated public source copies."""
import csv, hashlib, io, json, pathlib, os
from fastapi.testclient import TestClient
from shapely.geometry import shape, box
from public_admin_fixture import app, ROOT, ADMIN
client=TestClient(app)
manifest=json.loads((ROOT/'data/tiger/2025/manifest.json').read_text())
expected={x['layer']:x['output'] for x in manifest['layers']}
catalog={x['layer_id']:x for x in client.get('/gis/catalog').json()['layers']}
assert set(catalog)==ADMIN
assert all(catalog[x]['data_available'] and catalog[x]['access_default']=='PUBLIC' and catalog[x]['exportable'] for x in ADMIN)
results=[]
bbox={"type":"bbox","west":-66.20,"south":18.20,"east":-65.90,"north":18.50}
area=box(bbox["west"],bbox["south"],bbox["east"],bbox["north"])
# use an island-wide box larger than the complete public admin extent, not a global query
whole={"type":"bbox","west":-68.5,"south":16.5,"east":-64.5,"north":19.5}
municipios=None
for name,out in expected.items():
 raw=client.get(f'/geo/{name}.geojson');assert raw.status_code==200
 sha=hashlib.sha256(raw.content).hexdigest()
 assert sha==out['sha256'] and len(raw.content)==out['bytes']
 assert raw.headers['x-spiderweb-reference-sha256']==sha and int(raw.headers['x-spiderweb-reference-count'])==out['feature_count']
 features=raw.json()['features'];ids={f['properties']['GEOID'] for f in features};assert len(ids)==len(features)==out['feature_count']
 independent={f['properties']['GEOID'] for f in features if shape(f['geometry']).intersects(area)}
 invalid=sum(not shape(f['geometry']).is_valid for f in features)
 for geometry,expected_ids in [(bbox,independent),(whole,ids)]:
  q=client.post('/gis/query',json={'geometry':geometry,'layers':[name],'limit_per_layer':5000})
  assert q.status_code==200,q.text[:500]
  result=q.json()['layers'][0];actual={f['id'] for f in result['features']}
  assert actual==expected_ids and result['matched_count']==len(expected_ids) and result['excluded_count']==0 and not result['truncated']
  assert all(f['id']==f['properties']['GEOID'] for f in result['features'])
 sample=features[0]['properties']['GEOID']
 hits=client.get('/gis/search',params={'layers':name,'q':sample}).json()['hits']
 assert hits and hits[0]['feature_id']==sample
 if name=='municipios': municipios=features
 results.append({'layer':name,'exact_bytes':True,'count':len(ids),'public':True,'independent_aoi_count':len(independent),'invalid_shapes':invalid,'aoi_id_set_matches':True,'whole_id_set_matches':True,'canonical_search':True})
 print(name,'count',len(ids),'AOI',len(independent),'invalid',invalid,flush=True)
assert municipios is not None
# Public administrative reference only; report aggregate comparisons, not record coordinates.
names={'San Juan Municipio','Mayagüez Municipio','Arecibo Municipio','Vieques Municipio','Culebra Municipio'}
checked=0
for f in municipios:
 if f['properties']['NAME'] not in names: continue
 point=shape(f['geometry']).representative_point()
 response=client.get('/gis/identify',params={'layers':'municipios','lon':point.x,'lat':point.y,'tol_m':5})
 assert response.status_code==200
 data=response.json();geoid=f['properties']['GEOID']
 assert any(h['feature_id']==geoid and h['properties']['GEOID']==geoid for h in data['hits'])
 assert data['location']['municipio']['id']==geoid
 assert data['location']['grid_v2']['binding']=='CURSOR_LOOKUP_NOT_RECORD_BINDING'
 checked+=1
assert checked==5
# Independent export IDs, not a sum across sources.
qbody={'geometry':whole,'layers':['municipios'],'limit_per_layer':5000}
j=client.post('/gis/export',json={**qbody,'format':'geojson'})
assert j.status_code==200 and len(j.json()['features'])==78 and all(f['id']==f['properties']['GEOID'] for f in j.json()['features'])
c=client.post('/gis/export',json={**qbody,'format':'csv'})
rows=list(csv.DictReader(io.StringIO(c.text)))
assert len(rows)==78 and {r['feature_id'] for r in rows}=={f['properties']['GEOID'] for f in municipios}
# Negative source tests are confined to disposable copies.
canonical=ROOT/'data/municipios.geojson';original=canonical.read_bytes();shadow=ROOT/'outputs/municipios.geojson'
try:
 shadow.write_text('{"type":"FeatureCollection","features":[]}')
 assert client.get('/geo/municipios.geojson').content==original
 canonical.write_bytes(original.replace(b'San Juan',b'San Juax',1))
 r=client.get('/geo/municipios.geojson');assert r.status_code==503
 assert not next(l for l in client.get('/gis/catalog').json()['layers'] if l['layer_id']=='municipios')['data_available']
 assert client.post('/gis/query',json=qbody).status_code==503
 canonical.unlink()
 r=client.get('/geo/municipios.geojson');assert r.headers['x-spiderweb-reference-state']=='UNAVAILABLE' and not r.json()['features']
 unavailable=client.post('/gis/query',json=qbody).json()['layers'][0]
 assert unavailable['error'] and unavailable['matched_count']==0
finally:
 canonical.write_bytes(original);shadow.unlink(missing_ok=True)
assert hashlib.sha256(canonical.read_bytes()).hexdigest()==expected['municipios']['sha256']
output={'public_layers':results,'representative_point_matches':checked,'geojson_export':78,'csv_export':78,'stale_shadow_refused':True,'same_length_tamper_rejected':True,'missing_unavailable':True,'original_restored':True,'scope':'isolated public TIGER2025 admin only'}
out=pathlib.Path(os.environ['EVIDENCE']);out.mkdir(parents=True,exist_ok=True)
(out/'public-api-replay.json').write_text(json.dumps(output,indent=2))
print('PASS public source and derived identity, independent AOI, point, export and three negative cases',flush=True)
