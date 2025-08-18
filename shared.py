def get_env_value(key, env_file=".env", default=None):
    """Read a .env file and return the value for a given key.
    If the key is not found, warn the user and return the default value.
    """
    try:
        with open(env_file, "r") as f:
            for line in f:
                line = line.strip()
                # Skip empty lines and comments
                if not line or line.startswith("#"):
                    continue
                # Split key=value
                if "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() == key:
                        return v.strip().strip('"').strip("'")
        print(f"Warning: Key '{key}' not found in {env_file}. Using default: {default}")
        return default
    except FileNotFoundError:
        print(f"Warning: {env_file} file not found. Using default: {default}")
        return default