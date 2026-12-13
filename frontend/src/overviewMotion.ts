/** Play each marked section once when it first enters the viewport. */
export function observeOverviewSections(root: HTMLElement | null) {
  if (!root || typeof IntersectionObserver === 'undefined') return
  root.classList.add('motion-observing')
  const sections = root.querySelectorAll('[data-motion-section]')
  const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        entry.target.classList.add('motion-entered')
        observer.unobserve(entry.target)
      }
    }
  })
  sections.forEach(section => observer.observe(section))
  return () => {
    observer.disconnect()
    root.classList.remove('motion-observing')
    sections.forEach(section => section.classList.remove('motion-entered'))
  }
}
