export function fireConfetti(){
  const n=110;
  const colors=['#ff2f2f','#ff6a6a','#ffffff','#ffd166','#18d07e'];
  for(let i=0;i<n;i++){
    const p=document.createElement('div');
    p.style.position='fixed'; p.style.top='50%'; p.style.left='50%';
    const sz=6+Math.random()*7;
    p.style.width=sz+'px'; p.style.height=sz+'px';
    p.style.borderRadius=Math.random()>.5?'50%':'2px';
    p.style.background=colors[i%colors.length];
    p.style.transform=`translate(-50%,-50%) rotate(${Math.random()*360}deg)`;
    p.style.pointerEvents='none'; p.style.zIndex=9999; document.body.appendChild(p);
    const dx=(Math.random()-0.5)*2, dy=(Math.random()-0.9)*2.5, rot=(Math.random()-0.5)*900;
    const duration=1100+Math.random()*1100;
    p.animate(
      [{transform:p.style.transform,opacity:1},
       {transform:`translate(calc(-50% + ${dx*340}px), calc(-50% + ${dy*420}px)) rotate(${rot}deg)`,opacity:0}],
      {duration,easing:'cubic-bezier(.15,.65,.35,1)'}
    ).onfinish=()=>p.remove();
  }
}

// Кішкентай конфетти — дұрыс жауап кезінде батырманың үстінен
export function miniConfetti(x,y){
  const n=22;
  const colors=['#18d07e','#7af0bb','#ffffff','#ffd166'];
  for(let i=0;i<n;i++){
    const p=document.createElement('div');
    p.style.position='fixed'; p.style.left=x+'px'; p.style.top=y+'px';
    const sz=4+Math.random()*5;
    p.style.width=sz+'px'; p.style.height=sz+'px'; p.style.borderRadius='50%';
    p.style.background=colors[i%colors.length];
    p.style.pointerEvents='none'; p.style.zIndex=9999; document.body.appendChild(p);
    const ang=Math.random()*Math.PI*2, dist=40+Math.random()*90;
    p.animate(
      [{transform:'translate(0,0)',opacity:1},
       {transform:`translate(${Math.cos(ang)*dist}px, ${Math.sin(ang)*dist-40}px)`,opacity:0}],
      {duration:600+Math.random()*500,easing:'ease-out'}
    ).onfinish=()=>p.remove();
  }
}

// Эмодзи жарылысы — серия кезінде (🔥 т.б.)
export function emojiBurst(emoji='🔥', count=10){
  for(let i=0;i<count;i++){
    const p=document.createElement('div');
    p.textContent=emoji;
    p.style.position='fixed'; p.style.left=(20+Math.random()*60)+'vw'; p.style.top='100vh';
    p.style.fontSize=(22+Math.random()*22)+'px';
    p.style.pointerEvents='none'; p.style.zIndex=9999; document.body.appendChild(p);
    p.animate(
      [{transform:'translateY(0) rotate(0)',opacity:1},
       {transform:`translateY(-${55+Math.random()*40}vh) rotate(${(Math.random()-0.5)*120}deg)`,opacity:0}],
      {duration:1400+Math.random()*900,easing:'ease-out',delay:Math.random()*350}
    ).onfinish=()=>p.remove();
  }
}

export function toast(msg,type='ok'){
  const icons={ok:'✅', err:'❌', info:'💡', fire:'🔥'};
  const el=document.createElement('div');
  el.className='toast toast-'+type;
  el.innerHTML=`<span class="toast-ico">${icons[type]||icons.ok}</span><span>${msg}</span>`;
  document.body.appendChild(el);
  requestAnimationFrame(()=>el.classList.add('show'));
  setTimeout(()=>{ el.classList.remove('show'); setTimeout(()=>el.remove(),300); }, 2400);
}
