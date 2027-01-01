import apiClient from './client';

function downloadCsvBlob(data, title = 'export') {
  const safeName =
    String(title || 'export')
      .replace(/[^A-Za-z0-9_-]+/g, '_')
      .replace(/^_+|_+$/g, '') || 'export';
  const url = window.URL.createObjectURL(
    new Blob([data], { type: 'text/csv;charset=utf-8;' })
  );
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', `${safeName}.csv`);
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}

export async function getAdminOverview() {
  const { data } = await apiClient.get('/admin/overview');
  return data;
}

export async function getMonthlyActivityTrend(year, month) {
  const params = {};
  if (year !== undefined && year !== null) params.year = year;
  if (month !== undefined && month !== null) params.month = month;
  const { data } = await apiClient.get('/admin/activity-trend', { params });
  return data;
}

export async function listAdminStudents(search = '') {
  const params = search.trim() ? { search: search.trim() } : {};
  const { data } = await apiClient.get('/admin/students', { params });
  return data;
}

export async function listIncompleteStudents() {
  const { data } = await apiClient.get('/admin/students/incomplete');
  return data;
}

export async function exportIncompleteStudentsCsv() {
  const response = await apiClient.get('/admin/students/incomplete/export', {
    responseType: 'blob',
  });
  downloadCsvBlob(response.data, 'incomplete_profiles');
}

export async function getAdminStudentDetail(studentId) {
  const { data } = await apiClient.get(`/admin/students/${studentId}`);
  return data;
}

export async function previewAdminShortlist(payload) {
  const { data } = await apiClient.post('/admin/shortlist/preview', payload);
  return data;
}

export async function exportAdminShortlistPreviewCsv(payload, title = 'shortlist_preview') {
  const response = await apiClient.post('/admin/shortlist/export', payload, {
    responseType: 'blob',
  });
  downloadCsvBlob(response.data, title || 'shortlist_preview');
}

export async function saveAdminShortlist(payload) {
  const { data } = await apiClient.post('/admin/shortlist', payload);
  return data;
}

export async function listAdminShortlists() {
  const { data } = await apiClient.get('/admin/shortlists');
  return data;
}

export async function getAdminShortlistDetail(shortlistId) {
  const { data } = await apiClient.get(`/admin/shortlists/${shortlistId}`);
  return data;
}

export async function renameAdminShortlist(shortlistId, title) {
  const { data } = await apiClient.patch(`/admin/shortlists/${shortlistId}`, { title });
  return data;
}

export async function deleteAdminShortlist(shortlistId) {
  await apiClient.delete(`/admin/shortlists/${shortlistId}`);
}

export async function exportAdminShortlistCsv(shortlistId, title = 'shortlist') {
  const response = await apiClient.get(`/admin/shortlists/${shortlistId}/export`, {
    responseType: 'blob',
  });
  downloadCsvBlob(response.data, title || 'shortlist');
}
