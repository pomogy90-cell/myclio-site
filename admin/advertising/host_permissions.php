<?php
declare(strict_types=1);
// No legacy token fallback: only the host's current access service is trusted.
function myclio_can_link_advertising(array $actor): bool {
    if (!function_exists('ka_token') || !function_exists('ka_allowed')) return false;
    $token=$_SERVER['HTTP_X_TOKEN']??null;
    if (!is_string($token)) return false;
    try {
        $current=ka_token($token);
        if (!is_array($current)||!is_string($current['id']??null)||$current['id']!==($actor['id']??null)) return false;
        $role=$current['role']??null;
        if ($role==='owner') return ka_allowed($role,'save')===true;
        // Administrator attribution requires explicit host permission, not merely save access.
        return $role==='administrator' && function_exists('myclio_host_has_permission')
            && myclio_host_has_permission($current,'advertising_link')===true
            && ka_allowed($role,'save')===true;
    } catch (\Throwable $e) {return false;}
}
