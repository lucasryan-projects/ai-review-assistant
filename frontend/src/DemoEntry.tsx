import { useRef } from 'react'
import { theme } from '../config/theme'
import BrandMark from './BrandMark'
import './DemoEntry.css'

function Brand() {
  return <div className="entry-brand"><BrandMark />{theme.brand.name}</div>
}

function playExit(panel: HTMLElement | null, keyframes: Keyframe[], duration: number, navigate: () => void) {
  if (panel?.inert) return
  if (!panel?.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    navigate()
    return
  }
  panel.inert = true
  const animation = panel.animate(keyframes, {duration, easing: 'ease-in-out', fill: 'forwards'})
  const finish = () => { if (panel.isConnected) navigate() }
  void animation.finished.then(finish, finish)
}

export function DemoLogin({onSignIn}: {onSignIn: () => void}) {
  const card = useRef<HTMLElement>(null)
  return <main className="entry-login"><section ref={card} className="entry-card login-card">
    <Brand />
    <h1>Welcome back</h1>
    <p>Sign in to prepare for your next conversation.</p>
    <div className="login-persona">Manager Sign-in</div>
    <form onSubmit={event => {
      event.preventDefault()
      playExit(card.current, [
        {transform: 'rotateY(0deg)'},
        {transform: 'rotateY(180deg)'},
      ], 520, onSignIn)
    }}>
      <label>Username<input type="text" autoComplete="off" placeholder="Enter a demo username" /></label>
      <label>Password<input type="password" autoComplete="off" /></label>
      <button type="submit">Sign in</button>
    </form>
    <small>Demo only. Any username and password work.</small>
    <div className="login-card-back" aria-hidden="true"><BrandMark /></div>
  </section></main>
}
