// 完整界面和只读入口共用这些锁票前的可见性规则。
export const deliveriesOf = row => row?.execution?.goal_execution?.artifact_reviews || [];

export const sameBlindCandidate = (review, candidate) => Boolean(
  review && candidate &&
  review.candidate === candidate.assignment &&
  review.artifact_sha256 === candidate.artifact_sha256
);

export const blindRequired = (row, candidate) => sameBlindCandidate(row?.blind_review, candidate) ||
  Boolean(row?.acceptance_contract?.criteria?.some(item => item.required && item.verifier_id === 'blind-projection'));

const degradedBlindRequired = (row, candidate) => blindRequired(row, candidate) ||
  Boolean(row?.blind_review) || Boolean(row?.blind_status);

export const currentBlindStatus = (row, candidate) => row?.execution
  ? sameBlindCandidate(row.blind_review, candidate) && row.blind_review.current !== false && row.blind_review.status
  : row?.blind_status;

export const blindLocked = (row, candidate) => currentBlindStatus(row, candidate) === 'locked';

export const canReadInnerRepairs = row => {
  const candidate = deliveriesOf(row).at(-1);
  return !blindRequired(row, candidate) || blindLocked(row, candidate) || row?.execution?.status === 'completed';
};

export const isProtectedBlindCandidate = (row, candidate) => {
  if (!degradedBlindRequired(row, candidate)) return false;
  if (row?.execution?.status === 'completed') return false;
  return !blindLocked(row, candidate);
};

export const canReadPriorDeliveries = row => !degradedBlindRequired(row, null) || row?.execution?.status === 'completed';
