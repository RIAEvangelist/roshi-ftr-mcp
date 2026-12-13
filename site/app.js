document.addEventListener('DOMContentLoaded', () => {
  const cur = (location.pathname.split('/').pop() || 'index.html').toLowerCase();
  document.querySelectorAll('.nav-links a').forEach((a) => {
    const href = (a.getAttribute('href') || '').toLowerCase();
    a.classList.toggle('active', href === cur || (cur === '' && href === 'index.html'));
  });
});
