import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type * as maplibregl from "maplibre-gl";
import type { GisClient, IdentifyResponse, QueryResponse } from "../spatial/gis/gisApi";
import { downloadBlob } from "../spatial/gis/printMap";
import { useSpatialTools } from "./SpatialToolsPanel";

vi.mock("../spatial/gis/printMap", () => ({ downloadBlob: vi.fn() }));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}
function response(count: number): QueryResponse {
  return {contract_version:"gis-query/1.0",evidence_state:"COMPUTED",total_matched:count,summary:{},layers:[{
    layer_id:"municipios",matched_count:count,returned_count:0,excluded_count:0,truncated:false,error:null,features:[],
  }]};
}
const identified: IdentifyResponse = {point:{lon:-66,lat:18},tolerance_m:25,hits:[],location:{},evidence_state:"COMPUTED"};

function fixture() {
  const sources = new Map<string,{setData:ReturnType<typeof vi.fn>}>();
  const listeners = new Map<string,(e:unknown)=>void>();
  const map = {
    getSource:(id:string)=>sources.get(id),
    getLayer:()=>null,
    addSource:(id:string)=>sources.set(id,{setData:vi.fn()}),
    addLayer:vi.fn(),isStyleLoaded:()=>true,
    on:(name:string,cb:(e:unknown)=>void)=>listeners.set(name,cb),
    off:(name:string)=>listeners.delete(name),
    getBounds:()=>({getWest:()=>-67,getSouth:()=>18,getEast:()=>-65,getNorth:()=>19}),
  } as unknown as maplibregl.Map;
  const query=vi.fn<GisClient["query"]>();
  const identify=vi.fn<GisClient["identify"]>();
  const exportQuery=vi.fn<GisClient["exportQuery"]>();
  const client={query,identify,exportQuery} as unknown as GisClient;
  const interactionLockRef={current:false};
  const mapRef={current:map};
  let activeLayers=["municipios"];
  const gis={client,activeLayers:()=>activeLayers,exportable:()=>true};
  const mount=renderHook(({active})=>useSpatialTools({mapRef,mapReady:true,active,targets:{},interactionLockRef,gis}),{initialProps:{active:true}});
  const click=()=>act(()=>listeners.get("click")?.({lngLat:{lng:-66,lat:18}}));
  const radius=()=>{act(()=>mount.result.current.setMode("query"));act(()=>mount.result.current.setQueryArea("radius"));click();};
  return {...mount,query,identify,exportQuery,interactionLockRef,click,radius,setLayers:(ids:string[])=>{activeLayers=ids;mount.rerender({active:true});}};
}

describe("public spatial request generation",()=>{
  it("discards an in-flight radius query after an area edit; old export cannot be initiated",async()=>{
    const f=fixture();f.radius();
    const old=deferred<QueryResponse>();f.query.mockReturnValueOnce(old.promise);
    act(()=>f.result.current.runAreaQuery());
    act(()=>f.result.current.setQueryRadiusKm(5));
    await act(async()=>{old.resolve(response(1));await Promise.resolve();});
    expect(f.result.current.queryState.status).toBe("idle");
    act(()=>f.result.current.exportAreaQuery("geojson"));
    expect(f.exportQuery).not.toHaveBeenCalled();
  });
  it("does not let a late old response overwrite the newer query or export geometry",async()=>{
    const f=fixture();f.radius();
    const old=deferred<QueryResponse>(),fresh=deferred<QueryResponse>();
    f.query.mockReturnValueOnce(old.promise).mockReturnValueOnce(fresh.promise);
    act(()=>f.result.current.runAreaQuery());
    act(()=>f.result.current.setQueryRadiusKm(10));
    act(()=>f.result.current.runAreaQuery());
    await act(async()=>{fresh.resolve(response(10));await Promise.resolve();});
    await act(async()=>{old.resolve(response(1));await Promise.resolve();});
    expect(f.result.current.queryState).toMatchObject({status:"ready",data:{total_matched:10}});
    f.exportQuery.mockResolvedValueOnce(new Blob());
    await act(async()=>{f.result.current.exportAreaQuery("geojson");await Promise.resolve();});
    expect(f.exportQuery).toHaveBeenCalledWith({type:"radius",lon:-66,lat:18,radius_m:10000},["municipios"],"geojson");
  });
  it("clear invalidates an old identify and an already-dispatched export",async()=>{
    const f=fixture();act(()=>f.result.current.setMode("identify"));
    const old=deferred<IdentifyResponse>();f.identify.mockReturnValueOnce(old.promise);f.click();
    act(()=>f.result.current.clearAll());await act(async()=>{old.resolve(identified);await Promise.resolve();});
    expect(f.result.current.identifyState.status).toBe("idle");
    f.radius();f.query.mockResolvedValueOnce(response(1));await act(async()=>{f.result.current.runAreaQuery();await Promise.resolve();});
    const pending=deferred<Blob>();f.exportQuery.mockReturnValueOnce(pending.promise);vi.mocked(downloadBlob).mockClear();
    act(()=>f.result.current.exportAreaQuery("geojson"));act(()=>f.result.current.clearAll());
    await act(async()=>{pending.resolve(new Blob());await Promise.resolve();});
    expect(downloadBlob).not.toHaveBeenCalled();
  });
  it("deactivation clears mode, unlocks map interaction and ignores late replies",async()=>{
    const f=fixture();f.radius();expect(f.interactionLockRef.current).toBe(true);
    const old=deferred<QueryResponse>();f.query.mockReturnValueOnce(old.promise);act(()=>f.result.current.runAreaQuery());
    f.rerender({active:false});await act(async()=>{old.resolve(response(1));await Promise.resolve();});
    expect(f.interactionLockRef.current).toBe(false);
    expect(f.result.current.mode).toBe("off");expect(f.result.current.queryState.status).toBe("idle");
    f.click();f.rerender({active:true});expect(f.result.current.mode).toBe("off");
  });
  it("a changed active catalog scope discards prior result and prevents its export",async()=>{
    const f=fixture();f.radius();
    f.query.mockResolvedValueOnce(response(1));await act(async()=>{f.result.current.runAreaQuery();await Promise.resolve();});
    act(()=>f.setLayers(["barrios"]));
    expect(f.result.current.queryState.status).toBe("idle");
    act(()=>f.result.current.exportAreaQuery("geojson"));
    expect(f.exportQuery).not.toHaveBeenCalled();
  });
});
