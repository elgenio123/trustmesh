export async function api<T>(path:string, options:RequestInit={}):Promise<T> {
  const response=await fetch('/api'+path,{...options,headers:{'Content-Type':'application/json','X-TrustMesh':'operator',...options.headers}})
  if(!response.ok) {
    if(response.status===401&&!path.startsWith('/auth/'))window.dispatchEvent(new Event('trustmesh-signed-out'))
    const body=await response.json().catch(()=>({detail:'Network request failed'}))
    throw new Error(typeof body.detail==='string'?body.detail:'Please check the invoice fields and try again.')
  }
  return response.json()
}
export function post<T>(path:string,data:unknown={}) { return api<T>(path,{method:'POST',body:JSON.stringify(data)}) }
export const money=(cents:number)=>new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(cents/100)
export const clock=(value:string)=>new Date(value).toLocaleTimeString('en-GB',{hour12:false})
