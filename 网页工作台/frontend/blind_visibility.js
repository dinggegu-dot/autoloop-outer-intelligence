// 完整界面和只读入口共用这些锁票前的可见性规则。
export const deliveriesOf = row => row?.execution?.goal_execution?.artifact_reviews || [];

export const sameBlindCandidate = (review, candidate) => Boolean(
  typeof candidate?.assignment === 'string' && candidate.assignment.length > 0 &&
  typeof candidate.artifact_sha256 === 'string' && candidate.artifact_sha256.length > 0 &&
  review?.candidate === candidate.assignment &&
  review.artifact_sha256 === candidate.artifact_sha256
);

export const blindRequired = (row, candidate) => sameBlindCandidate(row?.blind_review, candidate) ||
  Boolean(row?.acceptance_contract?.criteria?.some(item => item.required && item.verifier_id === 'blind-projection'));

// 决策板和技术凭据也要识别摘要、历史和仅声明盲评验证器的工单。
export const isBlindTicket = row => Boolean(
  row?.blind_review || row?.blind_status || row?.blind_history?.length ||
  row?.acceptance_contract?.criteria?.some(item => item?.verifier_id === 'blind-projection')
);

const degradedBlindRequired = (row, candidate) => blindRequired(row, candidate) ||
  Boolean(row?.blind_review) || Boolean(row?.blind_status);

export const currentBlindStatus = (row, candidate) => row?.execution
  ? sameBlindCandidate(row.blind_review, candidate) && row.blind_review.current !== false && row.blind_review.status
  : row?.blind_status;

export const blindLocked = (row, candidate) => currentBlindStatus(row, candidate) === 'locked';

export const canReadTechnicalReceipts = row => {
  if (!isBlindTicket(row)) return true;
  const execution = row.execution;
  const candidate = execution?.status === 'completed' ? execution.goal_delivery : deliveriesOf(row).at(-1);
  // 摘要和历史条目只表示存在盲评。只有服务端核对过的当前锁票才能打开原始记录。
  const review = row.blind_review;
  return review?.current === true && review.status === 'locked' && sameBlindCandidate(review, candidate);
};

export const isProtectedBlindCandidate = (row, candidate) => {
  if (!degradedBlindRequired(row, candidate)) return false;
  if (row?.execution?.status === 'completed') return false;
  return !blindLocked(row, candidate);
};

export const canReadPriorDeliveries = row => !degradedBlindRequired(row, null) || row?.execution?.status === 'completed';
