// Existing ten-minute trigger. Both targets use the Genesis repository only.
const GENESIS_WORKFLOWS = ['self-heal.yml', 'nexus-genesis-autonomy-watchdog.yml'];
const GITHUB_API_VERSION = '2022-11-28';
const TOKEN_PROPERTY = 'GENESIS_EVE_DISPATCH_TOKEN';
const TRIGGER_HANDLER = 'watchdogTick';

function watchdogTick() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) return;
  try {
    const token = getDispatchToken_();
    const failures = [];
    for (const workflow of GENESIS_WORKFLOWS) {
      try {
        const url = workflowUrl_({repository: 'Maxhm007/Genesis-AI-Network', workflow});
        const read = path => {
          const response = githubFetch_(url + path, token, 'get');
          if (response.getResponseCode() !== 200) throw new Error('Read failed');
          return JSON.parse(response.getContentText());
        };
        if (read('').state !== 'active') throw new Error('Inactive');
        const runs = read('/runs?branch=main&per_page=20').workflow_runs;
        if (runs.some(run => run.status !== 'completed' ||
            (run.conclusion === 'success' && Date.now() - Date.parse(run.created_at) < 5 * 60000))) {
          console.log('Active or recent run for ' + workflow);
          continue;
        }
        const result = githubFetch_(url + '/dispatches', token, 'post', {ref: 'main'});
        if (![200, 204].includes(result.getResponseCode())) throw new Error('Dispatch failed');
        console.log('Dispatched Genesis ' + workflow);
      } catch (error) {
        failures.push(workflow);
      }
    }
    if (failures.length) throw new Error('Check Genesis workflows: ' + failures.join(', '));
  } finally {
    lock.releaseLock();
  }
}

function installTenMinutePeerWatchdog() {
  // Prove the credential and both workflow endpoints work before installing
  // a recurring trigger. This also immediately starts one peer check per repo.
  watchdogTick();

  // Replace any previous interval for this handler so reinstalling always
  // converges to exactly one ten-minute trigger.
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === TRIGGER_HANDLER) {
      ScriptApp.deleteTrigger(trigger);
    }
  });
  ScriptApp.newTrigger(TRIGGER_HANDLER).timeBased().everyMinutes(10).create();
  console.log('Ten-minute Genesis/Eve watchdog trigger is installed.');
}

/** Remove only this watchdog's time trigger; keep the token property intact. */
function removeTenMinutePeerWatchdog() {
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === TRIGGER_HANDLER) {
      ScriptApp.deleteTrigger(trigger);
    }
  });
  console.log('Genesis/Eve watchdog trigger removed.');
}

function getDispatchToken_() {
  const token = PropertiesService.getScriptProperties().getProperty(TOKEN_PROPERTY);
  if (!token) {
    throw new Error('Missing Script Property ' + TOKEN_PROPERTY +
      '. Add the fine-grained GitHub token in Project Settings first.');
  }
  return token.trim();
}

function workflowUrl_(peer) {
  return 'https://api.github.com/repos/' + peer.repository +
    '/actions/workflows/' + encodeURIComponent(peer.workflow);
}

function githubFetch_(url, token, method, payload) {
  const options = {
    method: method,
    headers: {
      Authorization: 'Bearer ' + token,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': GITHUB_API_VERSION,
    },
    muteHttpExceptions: true,
  };
  if (payload) {
    options.contentType = 'application/json';
    options.payload = JSON.stringify(payload);
  }
  return UrlFetchApp.fetch(url, options);
}

