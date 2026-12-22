import { apiClient } from './client';

export async function getTodayLearningTask(signal) {
  const { data } = await apiClient.get('/learning/today', { signal });
  return data;
}

export async function getLearningPlan(signal) {
  const { data } = await apiClient.get('/learning/plan', { signal });
  return data;
}

export async function getLearningHistory(signal) {
  const { data } = await apiClient.get('/learning/history', { signal });
  return data;
}

export async function getLearningPeers(signal) {
  const { data } = await apiClient.get('/learning/peers', { signal });
  return data;
}

export async function getSessionLearningSummary(sessionId, signal) {
  const { data } = await apiClient.get(`/learning/session-summary/${sessionId}`, { signal });
  return data;
}

export async function submitLearningTask(taskId, userResponse, idempotencyKey) {
  const { data } = await apiClient.post(`/learning/tasks/${taskId}/submit`, {
    user_response: userResponse,
    idempotency_key: idempotencyKey,
  });
  return data;
}

export async function refillBrokenStreak() {
  const { data } = await apiClient.post('/learning/streak/refill');
  return data;
}

export async function updateLearningPreferences(prefs) {
  const { data } = await apiClient.patch('/learning/preferences', prefs);
  return data;
}
