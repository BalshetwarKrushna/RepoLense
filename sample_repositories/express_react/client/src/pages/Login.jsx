import axios from 'axios';

export function LoginPage() {
  async function onSubmit(email, password) {
    await axios.post('/api/auth/login', { email, password });
  }
  return onSubmit;
}
