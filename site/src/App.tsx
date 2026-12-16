import { HashRouter, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { AccuracyPage } from './pages/AccuracyPage'
import { Home } from './pages/Home'
import { Item } from './pages/Item'

export default function App() {
  return (
    <HashRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Home />} />
          <Route path="item/:id" element={<Item />} />
          <Route path="accuracy" element={<AccuracyPage />} />
          <Route path="*" element={<Home />} />
        </Route>
      </Routes>
    </HashRouter>
  )
}
