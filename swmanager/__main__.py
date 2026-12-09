from .app import main

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'Unable to continue: {exc if isinstance(exc, ValueError) else type(exc).__name__}')
        raise SystemExit(1)
