import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import '@fontsource-variable/manrope';
import App from './App';
import './styles/global.css';

const root = document.getElementById('root');
if (!root) throw new Error('Не найден контейнер приложения.');

document.addEventListener('pointerdown', () => {
  document.documentElement.dataset.pointerInput = '';
}, { capture: true, passive: true });

document.addEventListener('keydown', (event) => {
  if (event.key === 'Tab') delete document.documentElement.dataset.pointerInput;
}, { capture: true });

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
