import { initializeApp } from 'firebase/app'
import { getAuth } from 'firebase/auth'

// Firebase web config from frontend/.env.local (see .env.example). These values identify the
// Firebase project; they are not secrets.
const config = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY,
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
  appId: import.meta.env.VITE_FIREBASE_APP_ID,
}

export const firebaseConfigured = Boolean(config.apiKey && config.authDomain && config.projectId && config.appId)

if (!firebaseConfigured) {
  console.error('BhojanaMitra: Firebase config missing. Copy frontend/.env.example to frontend/.env.local and fill it in.')
}

/** The Firebase Auth instance, or null when the app isn't configured. */
export const auth = firebaseConfigured ? getAuth(initializeApp(config)) : null
