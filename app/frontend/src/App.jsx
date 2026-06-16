import React from 'react'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { ReviewerProvider } from './context/ReviewerContext.jsx'
import TopNav from './components/TopNav.jsx'
import ChatDock from './components/ChatDock.jsx'
import OverviewPage from './pages/OverviewPage.jsx'
import ReviewQueuePage from './pages/ReviewQueuePage.jsx'

export default function App() {
  return (
    <BrowserRouter>
      <ReviewerProvider>
        <div className="app">
          <TopNav />
          <div className="shell">
            <main className="shell__main">
              <Routes>
                <Route path="/" element={<OverviewPage />} />
                <Route path="/review" element={<ReviewQueuePage />} />
                <Route path="/review/:uid" element={<ReviewQueuePage />} />
              </Routes>
            </main>
            <ChatDock />
          </div>
        </div>
      </ReviewerProvider>
    </BrowserRouter>
  )
}
