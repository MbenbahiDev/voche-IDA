import { createRoot } from 'react-dom/client'
import { QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter } from 'react-router-dom'
import { Toaster } from 'sonner'
import { queryClient } from './lib/reactQuery'
import { AuthProvider } from './contexts/AuthContext'
import { ThemeProvider, useTheme } from './contexts/ThemeContext'
import './index.css'
import App from './App.tsx'

function VocheToaster() {
  const { theme } = useTheme();
  return (
    <Toaster 
      position="bottom-right" 
      richColors 
      expand={true}
      duration={3000}
      visibleToasts={4}
      gap={12}
      theme={theme as 'light' | 'dark' | 'system'}
      toastOptions={{
        className: 'voche-toast-premium',
      }}
    />
  );
}

// The old demo data and settings were kept in the browser under these keys: clear them
try {
  for (const key of ['voche_app_state', 'voce_privacy', 'voce_notifications']) localStorage.removeItem(key)
} catch {
  // storage unavailable (private mode): nothing to clear
}

createRoot(document.getElementById('root')!).render(

  <QueryClientProvider client={queryClient}>
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <ThemeProvider>
        <AuthProvider>
          <App />
          <VocheToaster />
        </AuthProvider>
      </ThemeProvider>
    </BrowserRouter>
  </QueryClientProvider>

)
