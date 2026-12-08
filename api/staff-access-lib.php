<?php
declare(strict_types=1);
/**
 * MYCLIO employee invitation primitives. Not an HTTP endpoint.
 * Caller MUST authenticate owner, enforce CSRF and verify employee ID.
 * Store JSON outside public_html with restrictive permissions.
 */
function staff_access_update(string $file, callable $mutate) {
    $handle = fopen($file, 'c+');
    if (!$handle) throw new RuntimeException('Storage unavailable');
    try {
        if (!flock($handle, LOCK_EX)) throw new RuntimeException('Lock failed');
        rewind($handle);
        $raw = stream_get_contents($handle);
        $data = $raw === '' ? [] : json_decode($raw, true, 512, JSON_THROW_ON_ERROR);
        if (!is_array($data)) throw new RuntimeException('Invalid store');
        [$next, $result] = $mutate($data);
        $encoded = json_encode($next, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
        rewind($handle);
        if (!ftruncate($handle, 0) || fwrite($handle, $encoded) !== strlen($encoded)) throw new RuntimeException('Write failed');
        fflush($handle);
        @chmod($file, 0600);
        return $result;
    } finally {
        flock($handle, LOCK_UN);
        fclose($handle);
    }
}
function staff_access_invite(string $file, string $employeeId, int $ttl = 86400): string {
    if ($employeeId === '' || $ttl < 60 || $ttl > 604800) throw new InvalidArgumentException('Invalid invitation');
    $token = bin2hex(random_bytes(32));
    staff_access_update($file, static function(array $data) use ($employeeId, $ttl, $token): array {
        $row = $data[$employeeId] ?? [];
        $row['invitation_hash'] = hash('sha256', $token);
        $row['invitation_expires'] = time() + $ttl;
        $row['disabled'] = false;
        $data[$employeeId] = $row;
        return [$data, true];
    });
    return $token; // display only once; never log or persist plaintext
}
function staff_access_activate(string $file, string $employeeId, string $token, string $password): bool {
    if (strlen($password) < 12 || !preg_match('/^[a-f0-9]{64}$/D', $token)) return false;
    return staff_access_update($file, static function(array $data) use ($employeeId, $token, $password): array {
        $row = $data[$employeeId] ?? null;
        if (!is_array($row) || ($row['disabled'] ?? false) ||
            ($row['invitation_expires'] ?? 0) < time() ||
            !hash_equals((string)($row['invitation_hash'] ?? ''), hash('sha256', $token))) return [$data, false];
        $row['password_hash'] = password_hash($password, PASSWORD_DEFAULT);
        unset($row['invitation_hash'], $row['invitation_expires']);
        $row['activated_at'] = time();
        $data[$employeeId] = $row;
        return [$data, true];
    });
}
function staff_access_revoke(string $file, string $employeeId): void {
    staff_access_update($file, static function(array $data) use ($employeeId): array {
        if (isset($data[$employeeId])) {
            $data[$employeeId]['disabled'] = true;
            unset($data[$employeeId]['invitation_hash'], $data[$employeeId]['invitation_expires']);
            $data[$employeeId]['session_version'] = ($data[$employeeId]['session_version'] ?? 0) + 1;
        }
        return [$data, true];
    });
}
