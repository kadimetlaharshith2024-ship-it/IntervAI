import { apiClient } from './client';

const inFlightGets = new Map();

function dedupedGet(url, signal) {
  // Skip sharing when the caller provides an AbortSignal so one cancel cannot kill another request
  if (signal) {
    return apiClient.get(url, { signal }).then(({ data }) => data);
  }

  const existing = inFlightGets.get(url);
  if (existing) {
    return existing;
  }

  const request = apiClient
    .get(url)
    .then(({ data }) => data)
    .finally(() => {
      inFlightGets.delete(url);
    });
  inFlightGets.set(url, request);
  return request;
}

export function isAbortError(err) {
  return (
    err?.name === 'AbortError' ||
    err?.name === 'CanceledError' ||
    err?.code === 'ERR_CANCELED'
  );
}

export async function getTodayLearningTask(signal) {
  return dedupedGet('/learning/today', signal);
}

export async function getLearningPlan(signal) {
  return dedupedGet('/learning/plan', signal);
}

export async function getLearningHistory(signal) {
  return dedupedGet('/learning/history', signal);
}

export async function getLearningPeers(signal) {
  return dedupedGet('/learning/peers', signal);
}

export async function getSessionLearningSummary(sessionId, signal) {
  return dedupedGet(`/learning/session-summary/${sessionId}`, signal);
}

export async function startLearningTaskLesson(taskId) {
  const { data } = await apiClient.post(`/learning/tasks/${taskId}/start-lesson`, {}, { timeout: 45000 });
  return data;
}

export async function generateLearningTaskQuestions(taskId) {
  const { data } = await apiClient.post(`/learning/tasks/${taskId}/generate-questions`, {}, { timeout: 45000 });
  return data;
}

export async function submitLearningTask(taskId, payloadOrResponse, idempotencyKey) {
  const body =
    typeof payloadOrResponse === 'object' && payloadOrResponse !== null
      ? {
          user_response: payloadOrResponse.userResponse ?? payloadOrResponse.user_response ?? 'MCQ task',
          mcq_answers: payloadOrResponse.mcqAnswers ?? payloadOrResponse.mcq_answers ?? [],
          idempotency_key: payloadOrResponse.idempotencyKey ?? payloadOrResponse.idempotency_key ?? idempotencyKey,
        }
      : {
          user_response: payloadOrResponse || 'MCQ task',
          mcq_answers: [],
          idempotency_key: idempotencyKey,
        };

  const { data } = await apiClient.post(`/learning/tasks/${taskId}/submit`, body, { timeout: 45000 });
  return data;
}

export async function retryLearningTask(taskId) {
  const { data } = await apiClient.post(`/learning/tasks/${taskId}/retry`, {}, { timeout: 20000 });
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

export async function getRewardsCatalog(signal) {
  return dedupedGet('/learning/rewards', signal);
}

export async function convertExpToStreakPoints(expAmount, idempotencyKey) {
  const { data } = await apiClient.post('/learning/streak-points/convert', {
    exp_amount: expAmount,
    idempotency_key: idempotencyKey,
  });
  return data;
}

export async function redeemReward(rewardCode) {
  const { data } = await apiClient.post('/learning/rewards/redeem', {
    reward_code: rewardCode,
  });
  return data;
}
