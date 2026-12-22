// Shared UI interactions: accessible mobile navigation modal & portfolio category filtering
document.addEventListener('DOMContentLoaded', () => {
  // --- Mobile Navigation Modal ---
  const menuButton = document.getElementById('mobile-menu-button');
  const closeButton = document.getElementById('close-popup-button');
  const modalOverlay = document.getElementById('popup-menu-overlay');
  const modalMenu = document.getElementById('popup-menu');

  const openMenu = () => {
    if (!modalMenu || !modalOverlay) return;
    modalOverlay.classList.add('is-open');
    modalMenu.classList.add('is-open');
    modalMenu.setAttribute('aria-hidden', 'false');
    if (menuButton) menuButton.setAttribute('aria-expanded', 'true');
    document.body.style.overflow = 'hidden';
    if (closeButton) closeButton.focus();
  };

  const closeMenu = () => {
    if (!modalMenu || !modalOverlay) return;
    modalOverlay.classList.remove('is-open');
    modalMenu.classList.remove('is-open');
    modalMenu.setAttribute('aria-hidden', 'true');
    if (menuButton) {
      menuButton.setAttribute('aria-expanded', 'false');
      menuButton.focus();
    }
    document.body.style.overflow = '';
  };

  if (menuButton) menuButton.addEventListener('click', openMenu);
  if (closeButton) closeButton.addEventListener('click', closeMenu);
  if (modalOverlay) modalOverlay.addEventListener('click', closeMenu);

  if (modalMenu) {
    modalMenu.querySelectorAll('a').forEach((link) => {
      link.addEventListener('click', closeMenu);
    });
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && modalMenu && modalMenu.classList.contains('is-open')) {
      closeMenu();
    }
  });

  // Close mobile menu automatically when resizing to desktop breakpoint
  window.addEventListener('resize', () => {
    if (window.innerWidth >= 768 && modalMenu && modalMenu.classList.contains('is-open')) {
      closeMenu();
    }
  });

  // --- Portfolio Filtering ---
  const filterButtons = document.querySelectorAll('#portfolio-filters [data-filter]');
  const portfolioCards = document.querySelectorAll('#portfolio-list .portfolio-card');
  const emptyState = document.getElementById('no-results-message');

  if (filterButtons.length && portfolioCards.length) {
    filterButtons.forEach((btn) => {
      btn.addEventListener('click', () => {
        const selected = btn.getAttribute('data-filter');

        filterButtons.forEach((b) => {
          const active = b === btn;
          b.classList.toggle('is-active', active);
          b.setAttribute('aria-pressed', String(active));
        });

        let visibleCount = 0;
        portfolioCards.forEach((card) => {
          const category = card.getAttribute('data-category');
          const matches = selected === 'all' || category === selected;
          card.hidden = !matches;
          if (matches) visibleCount += 1;
        });

        if (emptyState) {
          emptyState.hidden = visibleCount > 0;
        }
      });
    });
  }

  // --- Resume Print Button ---
  const printResumeBtn = document.getElementById('print-resume-btn');
  if (printResumeBtn) {
    printResumeBtn.addEventListener('click', () => window.print());
  }
});
