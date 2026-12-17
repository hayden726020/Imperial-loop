/*
 * Imperial Harness · R1-A 统一 API 客户端（UMD：浏览器全局 + Node 测试共用）
 * 职责：封装 /api/v1 请求与鉴权，绝不把任何密钥写入日志或回显到返回体。
 * 依赖：无（纯 fetch 封装，可注入 fetch 供测试）。
 */
(function (root, factory) {
  'use strict';
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.ImperialApi = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var TOKEN_KEY = 'imperial.actorToken';

  function createApiClient(options) {
    options = options || {};
    var fetchImpl = options.fetch || (typeof fetch !== 'undefined' ? fetch : null);
    var baseUrl = options.baseUrl || '/api/v1';
    var origin = options.origin || '';
    var storage = options.storage || (typeof localStorage !== 'undefined' ? localStorage : null);
    var token = options.token || null;

    if (!token && storage) {
      try { token = storage.getItem(TOKEN_KEY); } catch (e) { token = null; }
    }

    function setToken(t) {
      token = t ? String(t) : null;
      if (storage) {
        try {
          if (token) storage.setItem(TOKEN_KEY, token);
          else storage.removeItem(TOKEN_KEY);
        } catch (e) { /* 存储不可用时退化为内存态 */ }
      }
    }

    function getToken() { return token; }

    function clearToken() { setToken(null); }

    function buildHeaders(hasBody) {
      var h = { Accept: 'application/json' };
      if (token) h['X-Actor-Token'] = token;
      if (hasBody) h['Content-Type'] = 'application/json';
      return h;
    }

    function doFetch(method, url, body) {
      if (!fetchImpl) {
        return Promise.resolve({ ok: false, status: 0, data: { error: 'no_fetch' } });
      }
      var hasBody = body !== undefined && body !== null;
      var opts = { method: method, headers: buildHeaders(hasBody), credentials: 'same-origin' };
      if (hasBody) opts.body = JSON.stringify(body);
      return Promise.resolve(fetchImpl(url, opts))
        .then(function (res) {
          var status = res && typeof res.status === 'number' ? res.status : 0;
          var isOk = !!(res && res.ok);
          var parsing = res && typeof res.json === 'function'
            ? res.json().catch(function () { return null; })
            : Promise.resolve(null);
          return parsing.then(function (data) {
            return { ok: isOk, status: status, data: data };
          });
        })
        .catch(function (err) {
          return { ok: false, status: 0, data: { error: String((err && err.message) || err) } };
        });
    }

    function path(p) { return baseUrl + p; }

    var api = {
      baseUrl: baseUrl,
      setToken: setToken,
      getToken: getToken,
      clearToken: clearToken,
      request: function (method, p, body) { return doFetch(method, path(p), body); },

      health: function () { return doFetch('GET', origin + '/health'); },
      me: function () { return doFetch('GET', path('/auth/me')); },

      loginWithToken: function (typedToken) {
        var candidate = typedToken ? String(typedToken) : null;
        if (!fetchImpl) {
          return Promise.resolve({ ok: false, status: 0, data: { error: 'no_fetch' } });
        }
        // 仅对本次验证请求附加候选 token，绝不提前写入全局 token/storage，
        // 验证成功后才 setToken，避免并发请求带上未验证 token。
        var headers = { Accept: 'application/json' };
        if (candidate) headers['X-Actor-Token'] = candidate;
        var opts = { method: 'GET', headers: headers, credentials: 'same-origin' };
        return Promise.resolve(fetchImpl(path('/auth/me'), opts))
          .then(function (res) {
            var status = res && typeof res.status === 'number' ? res.status : 0;
            var isOk = !!(res && res.ok);
            var parsing = res && typeof res.json === 'function'
              ? res.json().catch(function () { return null; })
              : Promise.resolve(null);
            return parsing.then(function (data) {
              if (isOk) setToken(candidate);
              return { ok: isOk, status: status, data: data };
            });
          })
          .catch(function (err) {
            return { ok: false, status: 0, data: { error: String((err && err.message) || err) } };
          });
      },
      bootstrap: function (name) {
        return doFetch('POST', path('/auth/bootstrap'), { name: name || 'supreme-governor' }).then(function (r) {
          if (r.ok && r.data && r.data.token) setToken(r.data.token);
          return r;
        });
      },

      listProjects: function () { return doFetch('GET', path('/projects')); },
      listConversations: function (projectId) {
        return doFetch('GET', path('/projects/' + projectId + '/workbench/conversations'));
      },
      createConversation: function (projectId, body) {
        return doFetch('POST', path('/projects/' + projectId + '/workbench/conversations'), body);
      },
      listMessages: function (conversationId, afterSeq) {
        return doFetch('GET', path('/workbench/conversations/' + conversationId + '/messages?after_seq=' + (afterSeq || 0)));
      },
      sendMessage: function (projectId, body) {
        return doFetch('POST', path('/projects/' + projectId + '/router/messages'), body);
      },
      createIntent: function (projectId, intentText) {
        return doFetch('POST', path('/intents'), { project_id: projectId, intent_text: intentText });
      },

      taskDeliverySummary: function (taskId) {
        return doFetch('GET', path('/tasks/' + taskId + '/delivery-summary'));
      },
      taskEvents: function (taskId) {
        return doFetch('GET', path('/tasks/' + taskId + '/events'));
      },
      taskGraph: function (taskId, opts) {
        opts = opts || {};
        var q = '?max_depth=' + (opts.maxDepth || 4) + '&include_references=' + (opts.includeReferences === false ? 'false' : 'true');
        return doFetch('GET', path('/tasks/' + taskId + '/graph' + q));
      },
      submitAcceptance: function (taskId, body) {
        return doFetch('POST', path('/tasks/' + taskId + '/acceptance-reviews'), body);
      },
      rollback: function (projectId, body) {
        return doFetch('POST', path('/projects/' + projectId + '/release-rollbacks'), body);
      },
      reassign: function (taskId, body) {
        return doFetch('POST', path('/tasks/' + taskId + '/ownership'), body);
      }
    };

    return api;
  }

  return { createApiClient: createApiClient, TOKEN_KEY: TOKEN_KEY };
});
