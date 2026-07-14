#!/usr/bin/env ruby
# frozen_string_literal: true
# Unit test for warehouse_transforms.rb — the shared warehouse-dialect SQL
# transform + connection-type detector. Stdlib only.
# Run: ruby shared/lib/test_warehouse_transforms.rb

require_relative 'warehouse_transforms'

$failures = 0
def check(desc)
  ok = yield
  puts(ok ? "  [ok] #{desc}" : "  [FAIL] #{desc}")
  $failures += 1 unless ok
end

W = WarehouseTransforms

# --- apply: per-dialect rewrites ------------------------------------------
check('bigquery wraps ARRAY_AGG with array_to_string') do
  W.apply('SELECT ARRAY_AGG(name) FROM t', 'bigquery') ==
    "SELECT array_to_string(ARRAY_AGG(name), ', ') FROM t"
end
check('bigquery keeps IGNORE NULLS inside the wrap') do
  W.apply('SELECT ARRAY_AGG(x IGNORE NULLS) FROM t', 'bigquery') ==
    "SELECT array_to_string(ARRAY_AGG(x IGNORE NULLS), ', ') FROM t"
end
check('snowflake rewrites to LISTAGG') do
  W.apply('SELECT ARRAY_AGG(name) FROM t', 'snowflake') ==
    "SELECT LISTAGG(name, ', ') FROM t"
end
check('databricks rewrites collect_list') do
  W.apply('SELECT collect_list(name) FROM t', 'databricks') ==
    "SELECT array_join(collect_list(name), ', ') FROM t"
end
check('redshift casts to STRING_AGG') do
  W.apply('SELECT ARRAY_AGG(name) FROM t', 'redshift') ==
    "SELECT STRING_AGG(CAST(name AS VARCHAR), ', ') FROM t"
end
check('postgres casts to STRING_AGG') do
  W.apply('SELECT ARRAY_AGG(name) FROM t', 'postgres') ==
    "SELECT STRING_AGG(CAST(name AS VARCHAR), ', ') FROM t"
end
check('athena wraps with array_join') do
  W.apply('SELECT ARRAY_AGG(name) FROM t', 'athena') ==
    "SELECT array_join(array_agg(name), ', ') FROM t"
end

# --- apply: case-insensitivity + multiple hits ----------------------------
check('case-insensitive source function still rewritten') do
  W.apply('select array_agg(name) from t', 'snowflake') ==
    "select LISTAGG(name, ', ') from t"
end
check('all occurrences rewritten') do
  W.apply('SELECT ARRAY_AGG(a), ARRAY_AGG(b) FROM t', 'snowflake') ==
    "SELECT LISTAGG(a, ', '), LISTAGG(b, ', ') FROM t"
end

# --- apply: passthrough / short-circuit -----------------------------------
sql = 'SELECT ARRAY_AGG(name) FROM t'
check('mysql has no transform -> passthrough') { W.apply(sql, 'mysql') == sql }
check('unknown warehouse -> passthrough')      { W.apply(sql, 'unknown') == sql }
check('nil sql short-circuits to nil')         { W.apply(nil, 'snowflake').nil? }
check('empty sql short-circuits to empty')     { W.apply('', 'snowflake') == '' }
check('sql without ARRAY_AGG left alone') do
  s = 'SELECT SUM(amount) FROM t GROUP BY region'
  W.apply(s, 'snowflake') == s
end

# --- detect: missing args return "unknown" without a network call ---------
check('detect: nil base -> unknown')  { W.detect(nil, 'tok', 'conn') == 'unknown' }
check('detect: nil token -> unknown') { W.detect('https://x', nil, 'conn') == 'unknown' }
check('detect: nil conn -> unknown')  { W.detect('https://x', 'tok', nil) == 'unknown' }

# --- detect: connection-type mapping (stub Net::HTTP, no real network) -----
class FakeResp
  def initialize(body) = (@body = body)
  attr_reader :body
end

class FakeHTTP
  attr_accessor :use_ssl, :open_timeout, :read_timeout
  def initialize(payload) = (@payload = payload)
  def request(_req) = FakeResp.new(JSON.dump(@payload))
end

def with_stubbed_http(payload)
  orig = Net::HTTP.method(:new)
  Net::HTTP.define_singleton_method(:new) { |*_a| FakeHTTP.new(payload) }
  yield
ensure
  Net::HTTP.define_singleton_method(:new, orig)
end

with_stubbed_http('type' => 'Snowflake') do
  check('detect: type field maps to dialect') do
    W.detect('https://api.sigma', 'tok', 'conn') == 'snowflake'
  end
end
with_stubbed_http('connectionType' => 'postgresql') do
  check('detect: connectionType alias + postgresql normalized') do
    W.detect('https://api.sigma', 'tok', 'conn') == 'postgres'
  end
end
with_stubbed_http('type' => 'oracle') do
  check('detect: unrecognized type -> unknown') do
    W.detect('https://api.sigma', 'tok', 'conn') == 'unknown'
  end
end

# --- detect: an exception anywhere falls back to "unknown" ----------------
begin
  orig = Net::HTTP.method(:new)
  Net::HTTP.define_singleton_method(:new) { |*_a| raise 'boom' }
  check('detect: network error falls back to unknown') do
    W.detect('https://api.sigma', 'tok', 'conn') == 'unknown'
  end
ensure
  Net::HTTP.define_singleton_method(:new, orig)
end

if $failures.zero?
  puts 'ALL PASS'
else
  puts "#{$failures} FAILURE(S)"
  exit 1
end
