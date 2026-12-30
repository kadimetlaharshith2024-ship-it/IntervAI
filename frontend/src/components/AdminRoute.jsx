import React from 'react';
import { Navigate, Outlet } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import LoadingScreen from './LoadingScreen';

export default function AdminRoute() {
  const { isAuthenticated, user, loading } = useAuth();

  if (loading) {
    return <LoadingScreen message="Verifying admin access..." />;
  }

  if (!isAuthenticated || user?.role !== 'admin') {
    return <Navigate to="/admin/login" replace />;
  }

  return <Outlet />;
}
