export function fireConfetti(){
  const n=70;
  for(let i=0;i<n;i++){
    const p=document.createElement('div');
    p.style.position='fixed'; p.style.top='50%'; p.style.left='50%';
    p.style.width='8px'; p.style.height='8px'; p.style.borderRadius='2px';
    p.style.background= i%3? '#ff2f2f' : (i%5? '#ff6a6a' : '#ffffff');
    p.style.transform=`translate(-50%,-50%) rotate(${Math.random()*360}deg)`;
    p.style.pointerEvents='none'; p.style.zIndex=9999; document.body.appendChild(p);
    const dx=(Math.random()-0.5)*2, dy=(Math.random()-0.9)*2.5, rot=(Math.random()-0.5)*720;
    const duration=900+Math.random()*900;
    p.animate(
      [{transform:p.style.transform,opacity:1},
       {transform:`translate(calc(-50% + ${dx*280}px), calc(-50% + ${dy*380}px)) rotate(${rot}deg)`,opacity:0}],
      {duration,easing:'ease-out'}
    ).onfinish=()=>p.remove();
  }
}
export function toast(msg,type='ok'){
  const el=document.createElement('div');
  el.className='toast'; el.textContent=msg;
  if(type==='err'){ el.style.borderColor='rgba(255,60,60,.5)'; el.style.color='#ffdede'; }
  document.body.appendChild(el);
  setTimeout(()=>{ el.remove(); }, 2200);
}
