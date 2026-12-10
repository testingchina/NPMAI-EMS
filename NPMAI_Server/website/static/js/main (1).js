const nav = document.getElementById('nav'), tg = document.getElementById('nav-toggle'), mm = document.getElementById('mobile-menu');
addEventListener('scroll', () => nav.classList.toggle('scrolled', scrollY > 12));
if (tg) tg.onclick = () => { mm.hidden = !mm.hidden; };
document.querySelectorAll('#mobile-menu a').forEach(a => a.addEventListener('click', () => { mm.hidden = true; }));
document.querySelectorAll('.cert-filter button').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('.cert-filter button').forEach(x => x.classList.toggle('on', x === b));
  document.querySelectorAll('.cert-item').forEach(li => { li.hidden = b.dataset.f !== 'all' && li.dataset.s !== b.dataset.f; });
}));
