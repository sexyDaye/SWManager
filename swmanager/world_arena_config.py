"""Account-independent RTA engine permissions; certification stays per account."""


def validation_accounts(config):
    if 'world_arena_validation_accounts' in config:
        if not isinstance(config['world_arena_validation_accounts'],list):
            raise ValueError('world_arena_validation_accounts must be a list')
        return tuple(config['world_arena_validation_accounts'])
    # Read old installations without retaining a single-account architecture.
    return (config.get('world_arena_account','account1'),)


def validate_permissions(config,active):
    accounts=validation_accounts(config)
    if (any(not isinstance(a,str) or a not in active for a in accounts)
            or len(set(accounts))!=len(accounts)):
        raise ValueError('월드아레나 검증 계정은 중복 없이 활성화된 계정으로 지정해야 합니다')
    raw=config.get('world_arena_validation_accounts')
    if raw is not None and not isinstance(raw,list):
        raise ValueError('world_arena_validation_accounts must be a list')

