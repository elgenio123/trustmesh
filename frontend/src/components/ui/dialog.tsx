import * as Primitive from '@radix-ui/react-dialog'
import { Square, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from './button'
export function Dialog({open,onOpenChange,title,description,children,wide=false,onStop,stopping=false}:{open:boolean;onOpenChange:(v:boolean)=>void;title:string;description:string;children:ReactNode;wide?:boolean;onStop?:()=>void;stopping?:boolean}) {
  return <Primitive.Root open={open} onOpenChange={onOpenChange}><Primitive.Portal><Primitive.Overlay className="dialog-overlay"/><Primitive.Content className={`dialog ${wide?'dialog-wide':''}`}><div className="dialog-heading"><div><Primitive.Title>{title}</Primitive.Title><Primitive.Description>{description}</Primitive.Description></div><div className="dialog-controls">{onStop&&<Button variant="destructive" size="sm" disabled={stopping} onClick={onStop}><Square size={12}/>{stopping?'Stopping…':'Stop run'}</Button>}<Primitive.Close aria-label="Close dialog" className="btn btn-icon btn-ghost"><X size={19}/></Primitive.Close></div></div>{children}</Primitive.Content></Primitive.Portal></Primitive.Root>
}
