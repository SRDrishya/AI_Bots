import { createContext, useContext, useEffect, useState } from 'react'
import { onAuthStateChanged, signOut as firebaseSignOut } from 'firebase/auth'
import { auth } from './firebase.js'

const AuthContext = createContext(null)

/** Who is signed in: { user, ready, signOut }. `user` is the Firebase user or null. */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [ready, setReady] = useState(!auth)   // without Firebase there is nothing to wait for

  useEffect(() => {
    if (!auth) return undefined
    return onAuthStateChanged(auth, (firebaseUser) => {
      setUser(firebaseUser)
      setReady(true)
    })
  }, [])

  const signOut = () => (auth ? firebaseSignOut(auth) : Promise.resolve())
  return <AuthContext.Provider value={{ user, ready, signOut }}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)

/** The signed-in user's ID token for API calls (Firebase refreshes it when needed), or null. */
export async function currentToken() {
  return auth?.currentUser ? auth.currentUser.getIdToken() : null
}

/** A short name for the header: display name, else phone number, else email. */
export function displayName(user) {
  return user?.displayName || user?.phoneNumber || user?.email || ''
}
