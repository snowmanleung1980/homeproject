(function(){
  const viewer=document.getElementById('viewer'), welcome=document.getElementById('welcome');
  const modal=document.getElementById('pwModal'), pwInput=document.getElementById('pwInput');
  const pwErr=document.getElementById('pwErr'), pwTitle=document.getElementById('pwTitle');
  let pendingId=null;
  function openTab(btn){
    document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));
    btn.classList.add('active');
    welcome.style.display='none'; viewer.style.display='block';
    viewer.src=btn.getAttribute('data-src');
    sessionStorage.setItem('lastTab',btn.getAttribute('data-id'));
  }
  document.querySelectorAll('.tab').forEach(btn=>btn.addEventListener('click',()=>{
    if(btn.classList.contains('locked')){
      pendingId=btn.getAttribute('data-id');
      pwTitle.textContent='🔒 '+btn.querySelector('.name').textContent;
      pwErr.textContent=''; pwInput.value=''; modal.classList.remove('hidden'); pwInput.focus();
    } else openTab(btn);
  }));
  document.getElementById('pwCancel').onclick=()=>modal.classList.add('hidden');
  document.getElementById('pwOk').onclick=submitPw;
  pwInput.addEventListener('keydown',e=>{if(e.key==='Enter')submitPw();});
  function submitPw(){
    const fd=new FormData();
    fd.append('action','unlock'); fd.append('id',pendingId); fd.append('password',pwInput.value);
    fetch('api.php',{method:'POST',body:fd}).then(r=>r.json()).then(j=>{
      if(j.ok){sessionStorage.setItem('lastTab',pendingId);location.reload();}
      else pwErr.textContent=j.msg||'錯誤';
    }).catch(()=>pwErr.textContent='網絡錯誤');
  }
  const last=sessionStorage.getItem('lastTab');
  if(last){const b=document.querySelector('.tab[data-id="'+last+'"]');
    if(b&&!b.classList.contains('locked'))openTab(b);}
})();