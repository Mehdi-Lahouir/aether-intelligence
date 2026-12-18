import {Component,ElementRef,Input,OnChanges} from '@angular/core';
import {
  createElement,Plus,ArrowUp,ArrowRight,ArrowLeft,Search,FileText,Library,MessagesSquare,Layers,
  ScanSearch,Clock3,PanelLeft,ChevronDown,ChevronRight,LogOut,Upload,LockKeyhole,Globe,
  X,Check,MoreHorizontal,Folder,Copy,FileUp,BookOpen,Quote,MessageSquare,ArrowUpRight,
  Ellipsis,Menu,Sparkles,Send,Trash2,LoaderCircle,Building2,SquarePen,UserRound,CheckCheck
} from 'lucide';

const icons={Plus,ArrowUp,ArrowRight,ArrowLeft,Search,FileText,Library,MessagesSquare,Layers,
  ScanSearch,Clock3,PanelLeft,ChevronDown,ChevronRight,LogOut,Upload,LockKeyhole,Globe,
  X,Check,MoreHorizontal,Folder,Copy,FileUp,BookOpen,Quote,MessageSquare,ArrowUpRight,
  Ellipsis,Menu,Sparkles,Send,Trash2,LoaderCircle,Building2,SquarePen,UserRound,CheckCheck};
@Component({selector:'ico',template:'',host:{'aria-hidden':'true'}})
export class Icon implements OnChanges{
  @Input({required:true}) name!:keyof typeof icons;
  constructor(private el:ElementRef){}
  ngOnChanges(){
    const node=createElement(icons[this.name]);
    node.setAttribute('stroke-width','1.75');
    this.el.nativeElement.replaceChildren(node);
  }
}

@Component({selector:'brand',template:`
  <svg width="34" height="34" viewBox="0 0 42 42" aria-hidden="true">
    <path d="M1 34 18 4h7L8.5 34z" fill="#0d938a"/>
    <path d="M13 34 27 9l4 7-10 18z" fill="#42c4ae"/>
    <path d="M25 34 33 20l8 14z" fill="#103d42"/>
  </svg><span>Aether</span>`})
export class Brand {}
