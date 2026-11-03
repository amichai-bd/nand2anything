(function(){
  'use strict';
  const narration=Array.from(document.querySelectorAll('.narration-details'));
  const button=document.getElementById('toggle-narration');
  button.addEventListener('click',function(){
    const open=narration.some(function(item){return !item.open;});
    narration.forEach(function(item){item.open=open;});
    button.textContent=open?'Hide narration':'Show narration';
    button.setAttribute('aria-pressed',String(open));
  });
  const navigation=document.getElementById('scene-navigation');
  const media=window.matchMedia('(min-width:951px)');
  function setNavigation(){navigation.open=media.matches;}
  setNavigation();
  if(media.addEventListener){media.addEventListener('change',setNavigation);}
  const navLinks=Array.from(document.querySelectorAll('.nav-list a'));
  navLinks.forEach(function(link){link.addEventListener('click',function(){if(!media.matches){navigation.open=false;}});});
  if('IntersectionObserver' in window){
    const observer=new IntersectionObserver(function(entries){
      entries.forEach(function(entry){if(entry.isIntersecting){navLinks.forEach(function(link){const active=link.hash==='#'+entry.target.id;link.classList.toggle('active',active);if(active){link.setAttribute('aria-current','location');}else{link.removeAttribute('aria-current');}});}});
    },{rootMargin:'-15% 0px -70% 0px',threshold:0});
    document.querySelectorAll('.scene').forEach(function(scene){observer.observe(scene);});
  }
  window.addEventListener('beforeprint',function(){narration.forEach(function(item){item.dataset.wasOpen=String(item.open);item.open=true;});});
  window.addEventListener('afterprint',function(){narration.forEach(function(item){item.open=item.dataset.wasOpen==='true';});});
}());
