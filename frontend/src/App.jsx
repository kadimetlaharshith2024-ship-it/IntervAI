import React from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import { ThemeProvider } from './context/ThemeContext';
import { AuthProvider, useAuth } from './context/AuthContext';
import ProtectedRoute from './components/ProtectedRoute';
import AdminRoute from './components/AdminRoute';
import AppLayout from './components/AppLayout';
import Login from './pages/Login';
import Register from './pages/Register';
import AdminLogin from './pages/AdminLogin';
import AdminDashboard from './pages/AdminDashboard';
import StudentProfile from './pages/StudentProfile';
import Dashboard from './pages/Dashboard';
import Resumes from './pages/Resumes';
import ResumeDetail from './pages/ResumeDetail';
import InterviewEntry from './pages/InterviewEntry';
import InterviewSession from './pages/InterviewSession';
import InterviewHistory from './pages/InterviewHistory';
import LearningRoadmap from './pages/LearningRoadmap';
import Rewards from './pages/Rewards';
import NotFound from './pages/NotFound';

function RootRedirect() {
  const { isAuthenticated, user, loading } = useAuth();
  if (loading) return null;
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  if (user?.role === 'admin') return <Navigate to="/admin" replace />;
  return <Navigate to={user?.profile_completed ? '/dashboard' : '/profile'} replace />;
}

export default function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <Routes>
        {/* Public Authentication Routes */}
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/admin/login" element={<AdminLogin initialMode="login" />} />
        <Route path="/admin/register" element={<AdminLogin initialMode="register" />} />
        <Route path="/" element={<RootRedirect />} />

        {/* Protected Admin Routes */}
        <Route element={<AdminRoute />}>
          <Route path="/admin" element={<AdminDashboard />} />
        </Route>

        {/* Protected Authenticated Student Routes */}
        <Route element={<ProtectedRoute />}>
          <Route element={<AppLayout />}>
            <Route path="/dashboard" element={<Dashboard />} />
            <Route path="/profile" element={<StudentProfile />} />
            <Route path="/resumes" element={<Resumes />} />
            <Route path="/resumes/:resumeId" element={<ResumeDetail />} />
            <Route path="/interview" element={<InterviewEntry />} />
            <Route path="/interview/:sessionId" element={<InterviewSession />} />
            <Route path="/history" element={<InterviewHistory />} />
            <Route path="/learning" element={<LearningRoadmap />} />
            <Route path="/rewards" element={<Rewards />} />
          </Route>
        </Route>

        {/* Fallback 404 Not Found */}
        <Route path="*" element={<NotFound />} />
      </Routes>
    </AuthProvider>
    </ThemeProvider>
  );
}