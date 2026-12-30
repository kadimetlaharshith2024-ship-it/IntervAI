import apiClient from './client';

export async function getAdminOverview() {
  const { data } = await apiClient.get('/admin/overview');
  return data;
}

export async function listAdminStudents(search = '') {
  const params = search.trim() ? { search: search.trim() } : {};
  const { data } = await apiClient.get('/admin/students', { params });
  return data;
}

export async function getAdminStudentDetail(studentId) {
  const { data } = await apiClient.get(`/admin/students/${studentId}`);
  return data;
}

export async function previewAdminShortlist(payload) {
  const { data } = await apiClient.post('/admin/shortlist/preview', payload);
  return data;
}

export async function saveAdminShortlist(payload) {
  const { data } = await apiClient.post('/admin/shortlist', payload);
  return data;
}

export async function listAdminShortlists() {
  const { data } = await apiClient.get('/admin/shortlists');
  return data;
}

export async function exportAdminShortlistCsv(shortlistId, title = 'shortlist') {
  const response = await apiClient.get(`/admin/shortlists/${shortlistId}/export`, {
    responseType: 'blob',
  });
  const safeName =
    String(title || 'shortlist')
      .replace(/[^A-Za-z0-9_-]+/g, '_')
      .replace(/^_+|_+$/g, '') || 'shortlist';
  const url = window.URL.createObjectURL(new Blob([response.data], { type: 'text/csv;charset=utf-8;' }));
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', `${safeName}.csv`);
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}
